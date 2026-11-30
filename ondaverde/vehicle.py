# -*- coding: utf-8 -*-
"""
Ambulância simulada.

O movimento NÃO é uma animação independente: a cada passo o veículo consulta a luz REAL que o motor
de fases (backend) mostra naquele instante para a via por onde ele chega, e decide:

  - VERDE ...... segue;
  - AMARELO .... para se ainda conseguir frear com conforto, senão atravessa (zona de dilema);
  - VERMELHO ... para na faixa de retenção, usando um perfil de frenagem  v <= sqrt(2·a·d).

Quando a luz abre, acelera de novo. É isso que torna a comparação COM x SEM onda verde fisicamente
significativa: a diferença de tempo vem de quantas vezes o veículo precisou parar.
"""
import math

from . import config as C
from .geo import eta_kinematic

LOOKAHEAD_M = 400.0
YELLOW_ASSUMED_S = 2.0   # duração de amarelo que o motorista supõe restar ao decidir parar ou atravessar
STOP_MARGIN_M = 0.3      # o veículo mira parar 30 cm antes da faixa (evita convergência assintótica)


class Vehicle:
    def __init__(self, codigo, geometry, scenario, atendimento_id=None, nivel="ALTA",
                 cruise_kmh=C.DEFAULT_CRUISE_KMH, accel=C.ACCEL_MPS2, t0=0.0):
        self.codigo = codigo
        self.geo = geometry
        self.awaiting_hospital = bool(geometry.route.get("aguardando_destino"))
        self.scenario = scenario
        self.atendimento_id = atendimento_id
        self.nivel = nivel
        self.accel = accel
        self.s = 0.0
        self.v = 0.0
        self.v_target = cruise_kmh / 3.6
        self.status = "EM_ANDAMENTO"          # EM_ANDAMENTO | PAUSADO | CONCLUIDO | INTERROMPIDO
        self.paused = False
        self.hold_until = 0.0
        self.t0 = t0
        self.t_end = None
        self.next_idx = 0                     # próximo cruzamento ainda não passado
        self.blocker = None                   # sid do semáforo que está segurando o veículo
        self.stats = {"parado_total_s": 0.0, "parado_semaforo_s": 0.0, "paradas": 0, "vermelho_forcado": 0}
        self.espera_by_sid = {}
        self.parou_sid = set()
        self.line_luz = {}                    # luz vista ao cruzar a FAIXA DE RETENÇÃO (critério de infração/onda cumprida)
        self.forced_sids = set()              # cruzamentos que a ambulância não teve como parar (distância de frenagem)
        self.passagens = []
        self._was_stopped = False
        self.requested_at = t0                # ordem de solicitação (desempate)

    # ---- comandos --------------------------------------------------------
    def set_speed_kmh(self, kmh):
        if not (C.MIN_CRUISE_KMH <= kmh <= C.MAX_CRUISE_KMH):
            raise ValueError(f"Velocidade deve ficar entre {C.MIN_CRUISE_KMH:.0f} e {C.MAX_CRUISE_KMH:.0f} km/h.")
        self.v_target = kmh / 3.6

    def pause(self):
        self.paused = True
        self.status = "PAUSADO"

    def resume(self):
        self.paused = False
        if self.status == "PAUSADO":
            self.status = "EM_ANDAMENTO"

    def simulate_stop(self, duration_s, now):
        if not (1 <= duration_s <= 300):
            raise ValueError("A duração da parada deve ficar entre 1 e 300 segundos.")
        self.hold_until = max(self.hold_until, now) + duration_s

    # ---- consultas -------------------------------------------------------
    @property
    def active(self):
        return self.status in ("EM_ANDAMENTO", "PAUSADO", "AGUARDANDO_DESTINO")

    def is_holding(self, now):
        return self.paused or now < self.hold_until

    def next_stop(self):
        return self.geo.stops[self.next_idx] if self.next_idx < len(self.geo.stops) else None

    def eta_to(self, s_target, now):
        """ETA (s) até a posição s_target ao longo da rota; None se o veículo está pausado sem previsão."""
        d = max(s_target - self.s, 0.0)
        if self.paused:
            return None
        v_ref = max(self.v_target, C.MIN_SPEED_MPS)
        hold = max(0.0, self.hold_until - now)
        if hold > 0:
            return hold + eta_kinematic(d, 0.0, v_ref, self.accel)
        return eta_kinematic(d, self.v, v_ref, self.accel)

    # ---- dinâmica --------------------------------------------------------
    def step(self, dt, now, light_fn):
        """Avança dt segundos. light_fn(sid, via) -> 'VERDE'|'AMARELO'|'VERMELHO'. Retorna passagens ocorridas."""
        if not self.active:
            return []
        if self.awaiting_hospital and self.s >= self.geo.length - 1e-6:
            self.s, self.v, self.status = self.geo.length, 0.0, "AGUARDANDO_DESTINO"
            return []
        holding = self.is_holding(now)
        target = 0.0 if holding else self.v_target

        limit, blocker, line_s, forced = math.inf, None, None, False
        # dentro da área de um cruzamento (da faixa de retenção até 8 m depois do centro)
        prev = self.geo.stops[self.next_idx - 1] if self.next_idx > 0 else None
        inside = bool(prev and self.s < prev["s"] + C.STOP_LINE_M)
        for stop in self.geo.stops[self.next_idx:]:
            d_line = stop["s"] - C.STOP_LINE_M - self.s
            if d_line > LOOKAHEAD_M:
                break
            if d_line < -0.05:
                inside = inside or self.s < stop["s"] + C.STOP_LINE_M
                continue                                  # já cruzou a faixa de retenção: comprometido
            luz = light_fn(stop["id"], stop["via"])
            if luz == "VERDE":
                continue
            if luz == "AMARELO" and d_line <= self.v ** 2 / (2 * C.COMFORT_DECEL_MPS2):
                # zona de dilema: não dá para parar com conforto. Se ainda dá para parar frenando no limite e o amarelo
                # não deve durar até a faixa (> YELLOW_ASSUMED_S), o motorista PARA; senão atravessa.
                can_hard_stop = d_line >= self.v ** 2 / (2 * C.MAX_DECEL_MPS2) + STOP_MARGIN_M
                if not (can_hard_stop and d_line / max(self.v, 0.1) > YELLOW_ASSUMED_S):
                    continue
            if luz == "VERMELHO" and d_line + STOP_MARGIN_M < self.v ** 2 / (2 * C.MAX_DECEL_MPS2):
                forced = True                             # não conseguiria parar nem frenando no limite
                self.forced_sids.add(stop["id"])
                self.stats["vermelho_forcado"] = len(self.forced_sids)
                continue
            v_allow = math.sqrt(2 * C.COMFORT_DECEL_MPS2 * max(d_line - STOP_MARGIN_M, 0.0))
            if v_allow < limit:
                limit, blocker, line_s = v_allow, stop, stop["s"] - C.STOP_LINE_M
        # "blocker" = semáforo fechado que impõe uma faixa de retenção à frente. O limite da faixa vale SEMPRE,
        # mesmo com o veículo pausado/em parada simulada (alvo 0): pausar na aproximação não pode "furar" o sinal.
        # Só conta como retido pelo semáforo (estatística de espera) quando ele de fato limita a velocidade.
        binding = blocker is not None and limit < target
        self.blocker = blocker["id"] if binding else None

        desired = min(target, limit)
        v0 = self.v
        if v0 < desired:
            v1 = min(desired, v0 + self.accel * dt)
        else:
            # com sinal fechado à frente, frear no limite de emergência (se o perfil confortável não cabe mais)
            dec = C.MAX_DECEL_MPS2 if (blocker is not None or forced or inside) else C.COMFORT_DECEL_MPS2
            v1 = max(desired, v0 - dec * dt)
        s1 = self.s + 0.5 * (v0 + v1) * dt
        if blocker is not None and s1 >= line_s:
            s1, v1 = line_s, 0.0
        self.s, self.v = s1, max(0.0, v1)

        # ---- estatísticas de parada
        stopped = self.v < C.STOPPED_MPS
        if stopped and (self.blocker or holding):
            self.stats["parado_total_s"] += dt
            if self.blocker and not holding:
                self.stats["parado_semaforo_s"] += dt
                self.espera_by_sid[self.blocker] = self.espera_by_sid.get(self.blocker, 0.0) + dt
                self.parou_sid.add(self.blocker)
                if not self._was_stopped:
                    self.stats["paradas"] += 1
        self._was_stopped = stopped and bool(self.blocker) and not holding

        # ---- luz ao cruzar a faixa de retenção (é o que vale para "passou no vermelho" e para a onda cumprida)
        for stop in self.geo.stops[self.next_idx:]:
            if stop["s"] - C.STOP_LINE_M > self.s + 1e-9:
                break
            self.line_luz.setdefault(stop["id"], light_fn(stop["id"], stop["via"]))

        # ---- passagens (ao atingir o centro do cruzamento)
        out = []
        while self.next_idx < len(self.geo.stops) and self.s >= self.geo.stops[self.next_idx]["s"] - 1e-9:
            stop = self.geo.stops[self.next_idx]
            luz = self.line_luz.pop(stop["id"], None) or light_fn(stop["id"], stop["via"])
            parou = stop["id"] in self.parou_sid
            rec = {"sid": stop["id"], "ordem": stop["ordem"], "t": now, "luz": luz,
                   "espera_s": round(self.espera_by_sid.get(stop["id"], 0.0), 2), "parou": parou,
                   "onda_cumprida": (luz == "VERDE" and not parou), "via": stop["via"],
                   "inevitavel": stop["id"] in self.forced_sids}
            self.passagens.append(rec)
            out.append(rec)
            self.next_idx += 1

        if self.s >= self.geo.length - 1e-6:
            self.s, self.v = self.geo.length, 0.0
            if self.awaiting_hospital:
                self.status = "AGUARDANDO_DESTINO"
            else:
                self.status = "CONCLUIDO"
                self.t_end = now
        return out
