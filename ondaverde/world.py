# -*- coding: utf-8 -*-
"""
Mundo da simulação: reúne motor de fases (um por cruzamento), ambulâncias, planejador de onda verde,
registro de eventos e persistência. É a FONTE DA VERDADE do sistema.

O tempo é SIMULADO (`self.t`, em segundos) e avançado por `step(dt)`. Em modo ao vivo, um laço em segundo
plano (app.py) chama `step` continuamente — com ou sem tela aberta —, multiplicando o tempo real por um fator
(1x, 2x, 5x...). Em experimentos o mesmo código roda sem esperar (tempo simulado acelerado), o que torna os
resultados reprodutáveis (mesma semente => mesmos resultados).
"""
import json
import threading

from . import config as C
from .geo import RouteGeometry
from .phase_engine import LIGHTS, PhaseEngine
from .vehicle import Vehicle
from .wave import WavePlanner
from .database import TIMING_COLS
from .speed_sensor import SimulatedSpeedSensor
from .route_planner import plan_to_call, plan_to_hospital, plan_from_current_position, RoutePlanError

SCENARIOS = ("COM_ONDA_VERDE", "SEM_ONDA_VERDE")
OV_LUZ = {"VERDE": "VERDE", "AMARELO": "AMARELO", "VERMELHO": "VERMELHO"}


class WorldError(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.code = code


class World:
    def __init__(self, db, rec, offsets=None, t0=0.0):
        self.db, self.rec = db, rec
        self.lock = threading.RLock()
        self.t = t0
        self.factor = C.DEFAULT_SIM_FACTOR
        self.vehicles = {}            # ambulâncias ATIVAS
        self.recent = {}              # codigo -> (Vehicle, resumo, t_fim): último atendimento encerrado
        self.priority_owner = {}
        self._eta_log_t = {}
        self._tel_t = {}
        self.event_count = 0
        self.alert_count = 0          # ALERTA + ERRO desde que o servidor iniciou
        self._pos_t = {}
        self.version = 0              # sobe a cada passo/evento: invalida caches de snapshot
        self.semaforos, self.routes = {}, {}
        self.engine = None
        self._offsets = offsets
        self.speed_sensor = SimulatedSpeedSensor()
        self.reload_network()
        self.planner = WavePlanner(self)

    # ------------------------------------------------------------------ rede
    def reload_network(self):
        """(Re)carrega cruzamentos e rotas do banco, preservando o estado das fases já em andamento."""
        with self.lock:
            sems = {s["id"]: s for s in self.db.list_semaforos()}
            self.semaforos = sems
            timings = {sid: {k: s[k] for k in TIMING_COLS} for sid, s in sems.items()}
            if self.engine is None:
                offs = self._offsets if self._offsets is not None else {sid: s["deslocamento_s"] for sid, s in sems.items()}
                self.engine = PhaseEngine(timings, self.t, offs)
            else:
                for sid, tm in timings.items():
                    if sid in self.engine.x:
                        self.engine.x[sid].update_timing(tm)
                    else:
                        self.engine.add(sid, tm, self.t)
                for sid in list(self.engine.x):
                    if sid not in timings:
                        self.engine.remove(sid)
            self.routes = {}
            for r in self.db.list_rotas():
                if all(p["semaforo_id"] in sems for p in r["paradas"]):
                    self.routes[r["id"]] = {"data": r, "geo": RouteGeometry(r)}

    # ---------------------------------------------------------------- eventos
    def emit(self, tipo, desc, sev="INFO", sid=None, amb=None, atend=None):
        self.event_count += 1
        self.version += 1
        if sev in ("ALERTA", "ERRO"):
            self.alert_count += 1
        return self.rec.event(tipo, desc, sev, t_sim=self.t, semaforo=sid, ambulancia=amb, atendimento_id=atend)

    @property
    def mode(self):
        return "EMERGENCIA" if self.vehicles else "NORMAL"

    def _light(self, sid, via):
        return self.engine.light_for(sid, via)

    def calculate_route(self, local_chamado_id):
        with self.lock:
            try:
                return plan_to_call(self, local_chamado_id)
            except RoutePlanError as e:
                raise WorldError(str(e), e.code)

    def start_atendimento_automatico(self, codigo, local_chamado_id,
                                     scenario="COM_ONDA_VERDE", nivel="ALTA", iniciado_por="operador",
                                     start_paused=False):
        with self.lock:
            route = self.calculate_route(local_chamado_id)
            self.routes[route["id"]] = {"data": route, "geo": RouteGeometry(route)}
            try:
                aid = self.start_atendimento(codigo, route["id"], scenario, nivel,
                                             iniciado_por=iniciado_por, start_paused=start_paused)
            except Exception:
                self.routes.pop(route["id"], None)
                raise
            return aid, route

    def choose_hospital(self, codigo, hospital_id):
        with self.lock:
            v = self._get_active(codigo)
            if not v.awaiting_hospital or v.s < v.geo.length - 1e-6:
                raise WorldError("O destino hospitalar só pode ser escolhido após a chegada ao chamado.", 409)
            try:
                leg = plan_to_hospital(self, v.geo.route["local_chamado_id"], hospital_id)
            except RoutePlanError as e:
                raise WorldError(str(e), e.code)
            try:
                v.geo.append_leg(leg)
            except ValueError as e:
                raise WorldError(str(e), 409)
            v.awaiting_hospital = False
            if v.status == "AGUARDANDO_DESTINO":
                v.status = "EM_ANDAMENTO"
            self.db.update_atendimento_destination(v.atendimento_id, hospital_id, leg["destino"]["nome"],
                                                   v.geo.route["nome"], v.geo.length)
            self.emit("DESTINO_HOSPITAL_DEFINIDO",
                      f"{codigo} seguirá do chamado em {v.geo.route['local_chamado_nome']} para {leg['destino']['nome']}; "
                      f"rota restante {leg['distancia_total_m']:.0f} m.", "INFO", amb=codigo, atend=v.atendimento_id)
            self.planner.force_log.add(codigo)
            return v.geo.route

    def recalculate_route(self, codigo):
        """Gera uma nova sugestão desde a posição atual até o destino do trecho ativo."""
        with self.lock:
            v = self._get_active(codigo)
            if v.s >= v.geo.length - 1e-6:
                raise WorldError("A ambulância já chegou ao destino deste trecho.", 409)
            lat, lon, _, _ = v.geo.position_at(v.s)
            try:
                leg = plan_from_current_position(
                    self, codigo, lat, lon, v.geo.route["destino_id"],
                    georef=v.geo.route.get("georef", "FICTICIO"),
                    call_id=v.geo.route.get("local_chamado_id"),
                )
            except RoutePlanError as e:
                raise WorldError(str(e), e.code)

            for stop in v.geo.stops[v.next_idx:]:
                self.planner.release(v, stop["id"], self.t)
            self.planner.forget(v)
            v.geo = v.geo.replace_remaining_leg(leg, v.s, max(self.t - v.t0, 0.0))
            v.next_idx = sum(1 for stop in v.geo.stops if stop["s"] <= v.s + 1e-6)
            v.line_luz.clear()
            v.blocker = None
            v._was_stopped = False
            v._stop_info = None
            self.db.update_atendimento_route(v.atendimento_id, v.geo.route["nome"], v.geo.length)
            self.planner.force_log.add(codigo)
            self.emit("ROTA_RECALCULADA",
                      f"Nova sugestão para {codigo} a partir da posição atual: "
                      f"{leg['distancia_total_m']:.0f} m até {leg['destino']['nome']}, "
                      f"considerando os cruzamentos e ciclos cadastrados agora.",
                      "INFO", amb=codigo, atend=v.atendimento_id)
            return v.geo.route

    # ------------------------------------------------------------- comandos
    def _get_active(self, codigo):
        v = self.vehicles.get(codigo)
        if not v:
            raise WorldError(f"A ambulância {codigo} não tem atendimento em andamento.", 409)
        return v

    def start_atendimento(self, codigo, route_id, scenario="COM_ONDA_VERDE", nivel="ALTA", speed_kmh=None,
                          iniciado_por="operador", start_paused=False, par_id=None, experimento_id=None):
        with self.lock:
            amb = self.db.get_ambulancia(codigo)
            if not amb:
                raise WorldError(f"Ambulância {codigo} não cadastrada.", 404)
            if codigo in self.vehicles:
                raise WorldError(f"A ambulância {codigo} já está em atendimento.", 409)
            if route_id not in self.routes:
                raise WorldError(f"Rota {route_id} inexistente ou inválida.", 404)
            if scenario not in SCENARIOS:
                raise WorldError("Cenário inválido (use COM_ONDA_VERDE ou SEM_ONDA_VERDE).")
            if nivel not in C.EMERGENCY_LEVELS:
                raise WorldError("Nível de emergência inválido (CRITICA, ALTA ou MEDIA).")
            try:
                kmh = C.DEFAULT_CRUISE_KMH if speed_kmh is None else float(speed_kmh)
            except (TypeError, ValueError):
                raise WorldError("Velocidade inválida.")
            r = self.routes[route_id]
            if r["geo"].length <= 0 or not r["data"]["paradas"] and r["geo"].length < 10:
                raise WorldError("A rota não tem comprimento válido.")
            origem_dado = self.rec.origem_dado
            aid = self.db.create_atendimento({
                "ambulancia": codigo, "rota_id": route_id, "rota_nome": r["data"]["nome"],
                "origem_id": r["data"]["origem_id"], "destino_id": r["data"]["destino_id"],
                "origem_nome": r["data"]["origem"]["nome"], "destino_nome": r["data"]["destino"]["nome"],
                "local_chamado_id": r["data"].get("local_chamado_id"),
                "local_chamado_nome": r["data"].get("local_chamado_nome"),
                "nivel_emergencia": nivel, "cenario": scenario, "origem_dado": origem_dado,
                "experimento_id": experimento_id, "par_id": par_id, "iniciado_por": iniciado_por,
                "distancia_total_m": round(r["geo"].length, 1), "fator_simulacao": self.factor,
                "parametros_json": json.dumps({"velocidade_kmh": kmh, "aceleracao_mps2": C.ACCEL_MPS2})})
            v = Vehicle(codigo, r["geo"], scenario, aid, nivel, kmh, C.ACCEL_MPS2, self.t)
            v.started = not start_paused
            v.iniciado_por = iniciado_por
            v.lost_sids = set()
            try:
                v.set_speed_kmh(kmh)
            except ValueError as e:
                self.db.execute("DELETE FROM atendimentos WHERE id = ?", (aid,))
                raise WorldError(str(e))
            was_normal = not self.vehicles
            self.vehicles[codigo] = v
            self.recent.pop(codigo, None)
            self.emit("ATENDIMENTO_INICIADO",
                      f"Atendimento #{aid} iniciado para {codigo} por {iniciado_por}: {r['data']['origem']['nome']} → "
                      f"{r['data']['destino']['nome']} ({r['data']['nome']}), emergência {nivel}, "
                      f"{'COM' if scenario == 'COM_ONDA_VERDE' else 'SEM'} onda verde.", "SUCESSO", amb=codigo, atend=aid)
            if was_normal and origem_dado == "SIMULACAO":
                self.emit("SISTEMA_EMERGENCIA", "Sistema em modo EMERGÊNCIA.", "ALERTA", amb=codigo, atend=aid)
            if start_paused:
                v.pause()
            else:
                self.emit("DESLOCAMENTO_INICIADO", f"{codigo} iniciou o deslocamento a {kmh:.0f} km/h.", "INFO",
                          amb=codigo, atend=aid)
            self.planner.force_log.add(codigo)
            return aid

    def pause(self, codigo):
        with self.lock:
            v = self._get_active(codigo)
            if v.paused:
                raise WorldError("O deslocamento já está pausado.", 409)
            v.pause()
            self.emit("DESLOCAMENTO_PAUSADO", f"{codigo} pausou o deslocamento (posição {v.s:.0f} m).", "ALERTA",
                      amb=codigo, atend=v.atendimento_id)
            self.planner.force_log.add(codigo)

    def resume(self, codigo):
        with self.lock:
            v = self._get_active(codigo)
            if not v.paused:
                raise WorldError("O deslocamento não está pausado.", 409)
            v.resume()
            first = not v.started
            v.started = True
            self.emit("DESLOCAMENTO_INICIADO" if first else "DESLOCAMENTO_RETOMADO",
                      f"{codigo} {'iniciou' if first else 'retomou'} o deslocamento.", "INFO",
                      amb=codigo, atend=v.atendimento_id)
            self.planner.force_log.add(codigo)

    def set_speed(self, codigo, kmh):
        with self.lock:
            v = self._get_active(codigo)
            try:
                kmh = float(kmh)
                old = v.v_target * 3.6
                v.set_speed_kmh(kmh)
            except (TypeError, ValueError) as e:
                raise WorldError(str(e) if str(e).startswith("Velocidade") else "Velocidade inválida.")
            self.emit("VELOCIDADE_ALTERADA", f"{codigo} alterou a velocidade-alvo de {old:.0f} para {kmh:.0f} km/h.",
                      "INFO", amb=codigo, atend=v.atendimento_id)
            self.planner.force_log.add(codigo)

    def simulate_stop(self, codigo, duration_s):
        with self.lock:
            v = self._get_active(codigo)
            try:
                v.simulate_stop(float(duration_s), self.t)
            except (TypeError, ValueError) as e:
                raise WorldError(str(e) if "parada" in str(e) else "Duração inválida.")
            self.emit("PARADA_SIMULADA", f"{codigo}: parada simulada de {float(duration_s):.0f} s (ex.: obstrução na via).",
                      "ALERTA", amb=codigo, atend=v.atendimento_id)
            self.planner.force_log.add(codigo)

    def finish(self, codigo, motivo="operador"):
        with self.lock:
            v = self._get_active(codigo)
            v.status = "INTERROMPIDO"
            v.t_end = self.t
            self._close(v)

    # ------------------------------------------------------------------ passo
    def step(self, dt=C.STEP_S):
        with self.lock:
            self.t += dt
            self.version += 1
            self.planner.update(self.t)
            for ev in self.engine.tick_all(self.t):
                self._on_engine_event(ev)
            for v in list(self.vehicles.values()):
                status_antes = v.status
                was = v._was_stopped
                for p in v.step(dt, self.t, self._light):
                    self._on_passage(v, p)
                if v.status == "AGUARDANDO_DESTINO" and status_antes != "AGUARDANDO_DESTINO":
                    self.emit("CHEGADA_AO_CHAMADO",
                              f"{v.codigo} chegou ao chamado em {v.geo.route['local_chamado_nome']}; aguardando escolha da UPA ou Santa Casa.",
                              "ALERTA", amb=v.codigo, atend=v.atendimento_id)
                if v._was_stopped and not was:
                    v._stop_info = (v.blocker, self.t)
                    self.emit("AMBULANCIA_PAROU", f"{v.codigo} parou diante do sinal fechado em {v.blocker} "
                              f"(posição {v.s:.0f} m).", "ALERTA", sid=v.blocker, amb=v.codigo, atend=v.atendimento_id)
                elif was and not v._was_stopped and getattr(v, "_stop_info", None):
                    sid0, t0 = v._stop_info
                    v._stop_info = None
                    self.emit("AMBULANCIA_RETOMOU", f"{v.codigo} retomou o deslocamento em {sid0} após esperar "
                              f"{self.t - t0:.1f} s pelo sinal.", "INFO", sid=sid0, amb=v.codigo, atend=v.atendimento_id)
                self._telemetry(v)
                if not v.active:
                    self._close(v)

    def _on_engine_event(self, ev):
        sid = ev["sid"]
        if ev["kind"] == "fase":
            de, para = ev["de"], ev["para"]
            (p0, t0), (p1, t1) = LIGHTS[de], LIGHTS[para]
            axis, luz = ("PRINCIPAL", p1) if p0 != p1 else ("TRANSVERSAL", t1)
            s = self.semaforos.get(sid, {})
            via = s.get("via_principal" if axis == "PRINCIPAL" else "via_transversal", axis.lower())
            owner = self.priority_owner.get(sid)
            atend = self.vehicles[owner].atendimento_id if owner in self.vehicles else None
            self.rec.phase_change(sid, de, para, p1, t1, ev["motivo"], self.t, atend)
            tipo = {"VERDE": "SEMAFORO_VERDE", "AMARELO": "SEMAFORO_AMARELO", "VERMELHO": "SEMAFORO_VERMELHO"}[luz]
            self.emit(tipo, f"{sid}: via {axis.lower()} ({via}) mudou para {luz} "
                            f"[{para}; {'prioridade' if ev['motivo'] == 'PRIORIDADE' else 'ciclo normal'}].",
                      "INFO", sid=sid, atend=atend)
        elif ev["kind"] == "janela_perdida":
            # atribui a CADA veículo que pediu prioridade neste cruzamento e cujo prazo (para abrir até 120 m)
            # não cabe na troca segura mais rápida possível; um único registro por atendimento e cruzamento
            x = self.engine.x[sid]
            need = x.min_time_until_green(ev["axis"], self.t)
            for v in self.vehicles.values():
                dl = self.planner.deadline.get((v.codigo, sid))
                if dl is None or sid in v.lost_sids or self.t + need <= dl + 1e-9:
                    continue
                v.lost_sids.add(sid)
                self.emit("JANELA_PERDIDA",
                          f"{sid}: janela verde PERDIDA para {v.codigo}: a troca segura leva no mínimo {need:.1f} s e o prazo "
                          f"para abrir antes de a ambulância chegar a 120 m é {max(dl - self.t, 0):.1f} s. "
                          "O verde não foi forçado.",
                          "ALERTA", sid=sid, amb=v.codigo, atend=v.atendimento_id)
        elif ev["kind"] == "retencao_maxima":
            self.emit("RETENCAO_MAXIMA", f"{sid}: verde mantido até o limite de segurança ({ev['cap']:.0f} s).",
                      "ALERTA", sid=sid)

    def _on_passage(self, v, p):
        sid = p["sid"]
        smp = self.planner.sample_for(v, sid)
        pred = real = None
        if smp:
            ts, pred = min(smp, key=lambda x: abs((p["t"] - x[0]) - C.ETA_HORIZON_S))
            real = p["t"] - ts
            p["eta_previsto_s"], p["eta_real_s"] = round(pred, 2), round(real, 2)
            p["erro_s"], p["erro_abs_s"] = round(real - pred, 2), round(abs(real - pred), 2)
            p["horizonte_s"] = round(real, 1)
        p["t_s"] = p["t"] - v.t0
        p["janela_perdida"] = sid in v.lost_sids
        self.rec.passage(v.atendimento_id, p)
        if p["onda_cumprida"]:
            txt = f"{v.codigo} passou por {sid} com sinal VERDE, sem parar"
        elif p["parou"]:
            txt = f"{v.codigo} passou por {sid} após esperar {p['espera_s']:.1f} s no sinal"
        else:
            txt = f"{v.codigo} atravessou {sid} com luz {OV_LUZ[p['luz']]}"
        if pred is not None:
            txt += f" (ETA previsto {pred:.1f} s, real {real:.1f} s)"
        sev = "INFO" if p["onda_cumprida"] else "ALERTA"
        if p["luz"] == "VERMELHO":
            sev = "ERRO"
            txt += " — INFRAÇÃO: não havia distância de frenagem para parar (limite físico do veículo simulado)"
        self.emit("PASSAGEM", txt + ".", sev, sid=sid, amb=v.codigo, atend=v.atendimento_id)
        granted = self.planner.release(v, sid, self.t)
        if granted:
            self.emit("PRIORIDADE_ENCERRADA", f"{sid}: prioridade de {v.codigo} encerrada após a passagem; "
                                              f"cruzamento volta ao ciclo normal.", "INFO", sid=sid, amb=v.codigo,
                      atend=v.atendimento_id)

    def _telemetry(self, v):
        if self.t - self._tel_t.get(v.codigo, -1e9) < 1.0 and v.active:
            return
        self._tel_t[v.codigo] = self.t
        lat, lon, _, _ = v.geo.position_at(v.s)
        nxt = v.next_stop()
        eta = self.planner.eta_cache.get((v.codigo, nxt["id"])) if nxt else None
        if v.active and self.t - self._pos_t.get(v.codigo, -1e9) >= C.POSITION_EVENT_PERIOD_S:
            self._pos_t[v.codigo] = self.t
            prox = (f"; próximo {nxt['id']} em {max(nxt['s'] - v.s, 0):.0f} m"
                    f"{'' if eta is None else f' (ETA {eta:.0f} s)'}") if nxt else "; sem cruzamentos à frente"
            self.emit("POSICAO_ATUALIZADA", f"{v.codigo} a {v.s:.0f} m de {v.geo.length:.0f} m "
                      f"({100 * v.s / v.geo.length:.0f}%), {v.v * 3.6:.0f} km/h{prox}.", "INFO", amb=v.codigo,
                      atend=v.atendimento_id)
        self.rec.telemetry(v.atendimento_id, (round(self.t - v.t0, 2), round(v.s, 1), round(v.v, 2),
                                              round(lat, 6), round(lon, 6), nxt["id"] if nxt else None,
                                              None if eta is None else round(eta, 2)))

    def _close(self, v):
        done = v.status == "CONCLUIDO"
        dur = max((v.t_end if v.t_end is not None else self.t) - v.t0, 0.001)
        pas = v.passagens
        errs = [p["erro_s"] for p in pas if p.get("erro_s") is not None]
        fields = {
            "status": v.status, "duracao_s": round(dur, 2), "tempo_parado_s": round(v.stats["parado_total_s"], 2),
            "tempo_parado_semaforo_s": round(v.stats["parado_semaforo_s"], 2), "numero_paradas": v.stats["paradas"],
            "velocidade_media_mps": round(v.s / dur, 3), "passagens_total": len(pas),
            "ondas_cumpridas": sum(1 for p in pas if p["onda_cumprida"]), "janelas_perdidas": len(v.lost_sids),
            "erro_eta_medio_s": round(sum(errs) / len(errs), 3) if errs else None,
            "erro_eta_abs_medio_s": round(sum(abs(e) for e in errs) / len(errs), 3) if errs else None,
        }
        self.db.finish_atendimento(v.atendimento_id, fields)
        self._telemetry(v)
        self.rec.flush(v.atendimento_id)
        if done:
            self.emit("ATENDIMENTO_CONCLUIDO",
                      f"Atendimento #{v.atendimento_id} concluído: {v.codigo} chegou ao destino em {dur:.0f} s "
                      f"({fields['numero_paradas']} parada(s), {fields['tempo_parado_semaforo_s']:.0f} s parado em semáforos).",
                      "SUCESSO", amb=v.codigo, atend=v.atendimento_id)
        else:
            self.emit("ATENDIMENTO_ENCERRADO", f"Atendimento #{v.atendimento_id} de {v.codigo} encerrado antes do destino.",
                      "ALERTA", amb=v.codigo, atend=v.atendimento_id)
        # prioridades deste veículo terminam; semáforos que ele segurava voltam ao ciclo normal
        for s in v.geo.stops[v.next_idx:]:
            self.planner.release(v, s["id"], self.t)
        self.planner.forget(v)
        self.vehicles.pop(v.codigo, None)
        self.recent[v.codigo] = (v, dict(fields, atendimento_id=v.atendimento_id), self.t)
        # Rotas automáticas pertencem apenas ao atendimento ativo. O registro recente
        # conserva a geometria no próprio veículo para exibição após a conclusão.
        if v.geo.route["id"].startswith("AUTO-"):
            self.routes.pop(v.geo.route["id"], None)
        if not self.vehicles and self.rec.origem_dado == "SIMULACAO":
            self.engine_clear_all()
            self.emit("SISTEMA_NORMAL", "Nenhuma ambulância em atendimento: todos os semáforos operam no ciclo normal.",
                      "INFO")

    def engine_clear_all(self):
        for x in self.engine.x.values():
            x.clear_priority()
        self.priority_owner.clear()

    def run_until_idle(self, max_s=3600.0, dt=C.STEP_S):
        """Modo headless (experimentos/testes): roda sem esperar até não restar ambulância ativa."""
        end = self.t + max_s
        while self.vehicles and self.t < end:
            self.step(dt)
        for v in list(self.vehicles.values()):      # estourou o limite: encerra como interrompido
            v.status, v.t_end = "INTERROMPIDO", self.t
            self._close(v)

    # --------------------------------------------------------------- visões
    def _vehicle_view(self, v, finished=False, t_fim=None):
        now = self.t
        lat, lon, heading, _ = v.geo.position_at(v.s)
        done, rest = v.geo.split(v.s)
        length = v.geo.length
        speed_kmh = self.speed_sensor.read_kmh(v)
        dur = (v.t_end if v.t_end is not None else now) - v.t0
        proximos, nxt = [], None
        for stop in v.geo.stops:
            passou = stop["ordem"] < v.next_idx
            eta = None if passou else self.planner.eta_cache.get((v.codigo, stop["id"]))
            x = self.engine.x[stop["id"]]
            luz = x.light_for(stop["via"])
            pr = x.priority
            axis = "P" if stop["via"] == "PRINCIPAL" else "T"
            tem_prio = bool(pr and pr[0] == axis and not passou and v.scenario == "COM_ONDA_VERDE"
                            and self.priority_owner.get(stop["id"]) is not None)
            row = {"sid": stop["id"], "nome": stop["nome"], "via": stop["via"], "ordem": stop["ordem"],
                   "lat": stop["lat"], "lon": stop["lon"], "dist_m": round(max(stop["s"] - v.s, 0.0), 1),
                   "eta_s": None if eta is None else round(eta, 1), "luz": luz, "passou": passou,
                   "prioridade": tem_prio, "preparando": bool(tem_prio and luz != "VERDE"),
                   "proxima_mudanca_s": round(x.next_change_in(now), 1)}
            proximos.append(row)
            if not passou and nxt is None:
                nxt = row
        eta_dest = None if v.paused or finished or v.status == "AGUARDANDO_DESTINO" else round(v.eta_to(length, now) or 0, 1)
        return {
            "codigo": v.codigo, "atendimento_id": v.atendimento_id, "status": v.status, "cenario": v.scenario,
            "nivel": v.nivel, "rota_id": v.geo.route["id"], "rota_nome": v.geo.route["nome"],
            "georef": v.geo.route.get("georef", "FICTICIO"),
            "origem": v.geo.route["origem"]["nome"], "destino": v.geo.route["destino"]["nome"],
            "local_chamado": v.geo.route.get("local_chamado_nome"),
            "aguardando_destino": v.status == "AGUARDANDO_DESTINO",
            "rota_dinamica": v.geo.route if v.geo.route.get("trajeto") else None,
            "lat": lat, "lon": lon, "heading": heading, "pos_m": round(v.s, 1), "v_kmh": speed_kmh,
            "velocidade_fonte": self.speed_sensor.source, "velocidade_simulada": self.speed_sensor.simulated,
            "dist_total_m": round(length, 1),
            "dist_percorrida_m": round(v.s, 1), "dist_restante_m": round(max(length - v.s, 0), 1),
            "tempo_decorrido_s": round(dur, 1), "eta_destino_s": eta_dest,
            "parada_restante_s": round(max(0.0, v.hold_until - now), 1), "pausado": v.paused,
            "bloqueado_por": v.blocker, "onda_verde_ativa": v.scenario == "COM_ONDA_VERDE" and v.active,
            "proximo": nxt, "semaforos": proximos, "trecho_percorrido": done, "trecho_restante": rest,
            "finalizado": finished, "finalizado_ha_s": None if t_fim is None else round(now - t_fim, 1),
            "paradas": v.stats["paradas"], "tempo_parado_s": round(v.stats["parado_total_s"], 1),
            "janelas_perdidas": len(v.lost_sids), "iniciado_por": v.iniciado_por,
            "ondas_cumpridas": sum(1 for p in v.passagens if p["onda_cumprida"]),
            "passagens": len(v.passagens),
        }

    def semaforo_view(self, sid):
        x, s, now = self.engine.x[sid], self.semaforos[sid], self.t
        sn = x.snapshot(now)
        etas = [(self.planner.eta_cache[(c, sid)], c) for c in self.vehicles if (c, sid) in self.planner.eta_cache]
        eta, eta_amb = min(etas) if etas else (None, None)
        situ = "NORMAL"
        if sn["prioridade_ativa"]:
            axis = "P" if sn["prioridade_via"] == "PRINCIPAL" else "T"
            situ = "PRIORIDADE" if x.light_for(axis) == "VERDE" else "PREPARANDO"
        return {"id": sid, "nome": s["nome"] or sid, "lat": s["lat"], "lon": s["lon"], "georef": s.get("georef", "FICTICIO"),
                "via_principal": s["via_principal"], "via_transversal": s["via_transversal"], **sn,
                "situacao": situ, "ambulancia_prioridade": self.priority_owner.get(sid),
                "eta_ambulancia_s": None if eta is None else round(eta, 1), "ambulancia_eta": eta_amb}

    def snapshot(self, only=None):
        """Estado completo para a interface. `only` = código de ambulância (painel da equipe)."""
        with self.lock:
            ambs = [self._vehicle_view(v) for v in self.vehicles.values() if only in (None, v.codigo)]
            for c, (v, _resumo, t_fim) in self.recent.items():
                if only in (None, c) and (only or self.t - t_fim < 30):
                    ambs.append(self._vehicle_view(v, True, t_fim))
            sems = [self.semaforo_view(sid) for sid in self.engine.x]
            sems.sort(key=lambda s: (len(s["id"]), s["id"]))
            cadastradas = self.db.query_one("SELECT COUNT(*) AS n FROM ambulancias WHERE ativo = 1")["n"]
            return {
                "t_sim": round(self.t, 1), "fator": self.factor, "modo": self.mode,
                "contagens": {"ambulancias": cadastradas, "em_atendimento": len(self.vehicles),
                              "semaforos": len(sems),
                              "semaforos_prioridade": sum(1 for s in sems if s["prioridade_ativa"]),
                              "eventos": self.event_count, "alertas": self.alert_count},
                "semaforos": sems, "ambulancias": ambs,
            }
