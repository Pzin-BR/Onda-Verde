# -*- coding: utf-8 -*-
"""
Planejador de ONDA VERDE ADAPTATIVA.

A cada passo da simulação, para cada ambulância em atendimento COM onda verde, e para cada cruzamento ainda
não passado da sua rota cujo ETA caiba no horizonte de coordenação:

    1. ETA  = tempo cinemático (posição, velocidade atual, velocidade-alvo, aceleração) até o cruzamento.
              Recalculado do zero a CADA passo: se a ambulância acelera, freia, para ou volta a andar,
              o ETA e a janela mudam imediatamente (nada é tabela fixa).
    2. Janela de passagem = [ETA - tol_antes, ETA + tol_depois]; a tolerância cresce com o ETA
              (quanto mais longe, mais incerta a previsão).
    3. Pedido de prioridade ao cruzamento: via por onde a rota chega + janela.

Vários pedidos no mesmo cruzamento (várias ambulâncias):
    - mesma via ......... não há conflito: as janelas são unidas e todas passam no mesmo verde;
    - vias diferentes ... só há conflito se as janelas (com folga de troca segura) se sobrepõem. Se não
                          se sobrepõem, ambas são atendidas em sequência. Se se sobrepõem, a política é:
                              1º nível de emergência (CRITICA > ALTA > MEDIA)
                              2º menor ETA
                              3º ordem de solicitação (quem pediu antes)
                          com histerese: quem já tem a troca em andamento não é tirado, salvo por um
                          nível de emergência estritamente maior. A perdedora recebe PRIORIDADE_RECUSADA
                          e segue o ciclo normal até a disputa se desfazer.

O planejador NUNCA comanda luzes: apenas entrega janelas ao motor de fases, que decide se a troca é segura
(e registra JANELA_PERDIDA quando não é).
"""
from . import config as C
from .phase_engine import AXIS_FROM_NAME, GREEN_OF, PHASE_ORDER


class Request:
    __slots__ = ("codigo", "axis", "w_start", "w_end", "eta", "rank", "order", "sid", "deadline")

    def __init__(self, codigo, sid, axis, w_start, w_end, eta, rank, order, deadline):
        self.codigo, self.sid, self.axis = codigo, sid, axis
        self.w_start, self.w_end, self.eta, self.rank, self.order = w_start, w_end, eta, rank, order
        self.deadline = deadline


def _committed_axis(x):
    """Eixo cuja prioridade o cruzamento já está efetivando (troca em andamento ou verde aberto)."""
    pr = x.priority
    if not pr:
        return None
    axis = pr[0]
    ph = x.phase
    other_green = GREEN_OF["T" if axis == "P" else "P"]
    if ph == other_green:
        return None                                       # ainda atendendo a via oposta: nada comprometido
    return axis


class WavePlanner:
    def __init__(self, world):
        self.w = world
        self.eta_cache = {}        # (codigo, sid) -> eta
        self._samples = {}         # (codigo, sid) -> [(t, eta)]
        self._last_eta_event = {}  # codigo -> (t, sid, eta, t_eta)
        self._requested = set()    # (atendimento_id, sid) cuja SOLICITAÇÃO já foi registrada
        self._granted = set()      # (atendimento_id, sid) já anunciados
        self._refused = set()      # (atendimento_id, sid) já anunciados
        self.deadline = {}         # (codigo, sid) -> prazo para o verde abrir sem a ambulância frear
        self.force_log = set()     # códigos para os quais registrar ETA_RECALCULADO já

    # ----------------------------------------------------------------- ETAs
    def sample_for(self, v, sid):
        return self._samples.pop((v.codigo, sid), [])

    def _record_eta(self, v, stop, eta, now):
        key = (v.codigo, stop["id"])
        self.eta_cache[key] = eta
        smp = self._samples.setdefault(key, [])
        if not smp or now - smp[-1][0] >= 0.5:
            smp.append((now, eta))
            if len(smp) > 1200:
                del smp[0]
        # telemetria de ETA (histórico persistido)
        last = self.w._eta_log_t.get(key, -1e9)
        if now - last >= C.ETA_LOG_PERIOD_S and v.atendimento_id:
            self.w._eta_log_t[key] = now
            luz = self.w.engine.light_for(stop["id"], stop["via"])
            self.w.rec.eta(v.atendimento_id, (round(now - v.t0, 2), stop["id"], round(eta, 2),
                                              round(stop["s"] - v.s, 1), luz))

    def _maybe_log_eta_change(self, v, stop, eta, now):
        """Gera o evento ETA_RECALCULADO só quando a previsão mudou de forma relevante (ou por comando)."""
        last = self._last_eta_event.get(v.codigo)
        forced = v.codigo in self.force_log
        if last:
            t_prev, sid_prev, eta_prev, _ = last
            expected = eta_prev - (now - t_prev) if sid_prev == stop["id"] else None
            diff = None if expected is None else eta - max(expected, 0.0)
            if not forced and (now - t_prev < 2.0 or (diff is not None and abs(diff) < C.ETA_EVENT_MIN_DELTA_S)):
                return
        elif not forced:
            self._last_eta_event[v.codigo] = (now, stop["id"], eta, now)   # 1ª previsão: só memoriza
            return
        self.force_log.discard(v.codigo)
        self._last_eta_event[v.codigo] = (now, stop["id"], eta, now)
        if last and last[1] == stop["id"]:
            delta = eta - max(last[2] - (now - last[0]), 0.0)
            txt = f"{delta:+.1f} s em relação ao previsto"
        else:
            txt = "previsão atualizada"
        self.w.emit("ETA_RECALCULADO",
                    f"ETA de {v.codigo} até {stop['id']} recalculado: {eta:.1f} s ({txt}); "
                    f"velocidade {v.v * 3.6:.0f} km/h.",
                    "INFO", sid=stop["id"], amb=v.codigo, atend=v.atendimento_id)

    # -------------------------------------------------------------- principal
    def update(self, now):
        w = self.w
        requests = {}
        for v in w.vehicles.values():
            if not v.active:
                continue
            first = True
            for stop in v.geo.stops[v.next_idx:]:
                eta = v.eta_to(stop["s"], now)
                if eta is None:                    # pausada sem previsão: não há janela a reservar
                    break
                self._record_eta(v, stop, eta, now)
                if first:
                    self._maybe_log_eta_change(v, stop, eta, now)
                    first = False
                if v.scenario != "COM_ONDA_VERDE" or eta > C.WAVE_HORIZON_S:
                    if eta > C.WAVE_HORIZON_S:
                        break
                    continue
                # O verde precisa estar aberto ANTES de o motorista ter de decidir frear: o ponto de decisão fica a
                # v/(2·a_conforto) segundos da faixa (≈ 2,8 s a 60 km/h; 3,7 s a 80 km/h). Por isso a antecedência
                # cresce com a velocidade (mais uma margem) e, como a previsão é mais incerta quanto mais longe, com o ETA.
                v_dec = max(v.v, v.v_target)
                tb = max(C.TOL_BEFORE_BASE_S, v_dec / (2 * C.COMFORT_DECEL_MPS2) + C.BRAKE_LEAD_MARGIN_S) + C.TOL_GROWTH * eta
                ta = C.TOL_AFTER_BASE_S + C.TOL_GROWTH * eta
                # prazo: instante limite para o verde abrir sem a ambulância precisar frear (ponto de decisão do motorista)
                deadline = now + eta - v_dec / (2 * C.COMFORT_DECEL_MPS2)
                self.deadline[(v.codigo, stop["id"])] = deadline
                requests.setdefault(stop["id"], []).append(Request(
                    v.codigo, stop["id"], AXIS_FROM_NAME[stop["via"]], now + eta - tb, now + eta + ta, eta,
                    C.EMERGENCY_LEVELS.get(v.nivel, 1), v.requested_at, deadline))
        for sid, x in w.engine.x.items():
            self._resolve(sid, x, requests.get(sid, []), now)

    def _sep(self, x):
        return x.t["amarelo_s"] + x.t["entrelinha_s"] + x.t["verde_minimo_s"]

    def _resolve(self, sid, x, reqs, now):
        w = self.w
        if not reqs:
            if sid in w.priority_owner:
                w.priority_owner.pop(sid, None)
            if x.priority:
                x.clear_priority()
            return
        for r in reqs:                                       # 1º: toda solicitação é registrada, antes da decisão
            v = w.vehicles[r.codigo]
            if (v.atendimento_id, sid) not in self._requested:
                self._requested.add((v.atendimento_id, sid))
                w.emit("PRIORIDADE_SOLICITADA",
                       f"{sid}: {r.codigo} solicitou prioridade na via {'principal' if r.axis == 'P' else 'transversal'} "
                       f"(ETA {r.eta:.1f} s; emergência {v.nivel.lower()}).", "INFO", sid=sid, amb=r.codigo,
                       atend=v.atendimento_id)
        inc = _committed_axis(x)
        order = sorted(reqs, key=lambda r: (-r.rank, 0 if r.axis == inc else 1, r.eta, r.order))
        sep = self._sep(x)
        accepted, refused = [], []
        for r in order:
            clash = any(a.axis != r.axis and r.w_start < a.w_end + sep and a.w_start < r.w_end + sep for a in accepted)
            (refused if clash else accepted).append(r)
        # a engine recebe UMA prioridade por vez: o grupo (mesma via) que chega primeiro
        accepted.sort(key=lambda r: r.w_start)
        axis = accepted[0].axis
        other_start = min((a.w_start for a in accepted if a.axis != axis), default=float("inf"))
        group = [a for a in accepted if a.axis == axis and a.w_start < other_start]
        w_start, w_end = min(a.w_start for a in group), max(a.w_end for a in group)
        x.set_priority(axis, w_start, w_end, min(a.deadline for a in group))
        best = min(group, key=lambda r: (-r.rank, r.eta, r.order))
        w.priority_owner[sid] = best.codigo
        for r in group:
            v = w.vehicles[r.codigo]
            key = (v.atendimento_id, sid)
            self._refused.discard(key)
            if key not in self._granted:
                self._granted.add(key)
                w.emit("PRIORIDADE_CONCEDIDA",
                       f"{sid}: prioridade concedida a {r.codigo} na via {'principal' if axis == 'P' else 'transversal'} "
                       f"(ETA {r.eta:.1f} s; janela de {w_start - now:.1f} a {w_end - now:.1f} s).",
                       "SUCESSO", sid=sid, amb=r.codigo, atend=v.atendimento_id)
        for r in refused:
            v = w.vehicles[r.codigo]
            key = (v.atendimento_id, sid)
            if key not in self._refused:
                self._refused.add(key)
                self._granted.discard(key)
                w.emit("PRIORIDADE_RECUSADA",
                       f"{sid}: prioridade recusada a {r.codigo} (ETA {r.eta:.1f} s): conflito com {best.codigo}, "
                       f"que prevalece (emergência, menor ETA, ordem de solicitação).",
                       "ALERTA", sid=sid, amb=r.codigo, atend=v.atendimento_id)

    def release(self, v, sid, now):
        """Passagem concluída: encerra a prioridade deste veículo naquele cruzamento."""
        w = self.w
        self._samples.pop((v.codigo, sid), None)
        self.eta_cache.pop((v.codigo, sid), None)
        self.deadline.pop((v.codigo, sid), None)
        granted = (v.atendimento_id, sid) in self._granted
        self._requested.discard((v.atendimento_id, sid))
        self._granted.discard((v.atendimento_id, sid))
        self._refused.discard((v.atendimento_id, sid))
        if w.priority_owner.get(sid) == v.codigo:
            w.priority_owner.pop(sid, None)
        # se ninguém mais pede, volta ao normal já; senão o próximo update() recompõe a janela dos demais
        others = any(o.active and o.codigo != v.codigo and o.scenario == "COM_ONDA_VERDE"
                     and any(s["id"] == sid for s in o.geo.stops[o.next_idx:]) for o in w.vehicles.values())
        if not others:
            w.engine.clear_priority(sid)
        return granted

    def forget(self, v):
        for k in [k for k in self._samples if k[0] == v.codigo]:
            self._samples.pop(k, None)
        for k in [k for k in self.eta_cache if k[0] == v.codigo]:
            self.eta_cache.pop(k, None)
        for k in [k for k in self.deadline if k[0] == v.codigo]:
            self.deadline.pop(k, None)
        self._last_eta_event.pop(v.codigo, None)
        self.force_log.discard(v.codigo)
