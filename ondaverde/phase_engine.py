# -*- coding: utf-8 -*-
"""
Motor de fases — controle de um cruzamento de duas vias conflitantes.

Evolução do motor da versão com hardware (V4/V5.1), mantendo suas garantias de segurança e
generalizando-o: agora as DUAS vias (principal e transversal) são simétricas e qualquer uma
pode receber prioridade.

Ciclo fixo, sempre nesta ordem:

    P_GREEN -> P_YELLOW -> CLEAR1 -> T_GREEN -> T_YELLOW -> CLEAR2 -> (volta)

    P = via principal, T = via transversal, CLEARn = "entrelinha" (todos vermelhos).

GARANTIAS (nunca violadas, nem com prioridade ativa):
  G1. Dois verdes conflitantes nunca coexistem: entre o fim de um verde e o início do outro há
      SEMPRE amarelo + entrelinha (todos vermelhos). A ordem do ciclo não é alterada.
  G2. Amarelo e entrelinha nunca são encurtados.
  G3. Um verde nunca é cortado antes do VERDE MÍNIMO.
  G4. Um verde estendido por prioridade nunca passa da RETENÇÃO MÁXIMA (a via transversal não fica
      esperando indefinidamente).
  G5. Se, respeitando G1–G4, não dá tempo de abrir o verde a tempo, NÃO se força nada: o motor
      sinaliza JANELA_PERDIDA.

PRIORIDADE: o planejador entrega uma janela [w_start, w_end] (tempo simulado) em que a via `axis`
precisa estar verde. O motor
  - estende o verde atual da via (até a retenção máxima) se ele já é da via prioritária;
  - se o verde atual é da via oposta, encerra-o NO ÚLTIMO MOMENTO possível
    (w_start - amarelo - entrelinha), mantendo o máximo de serviço normal à via oposta.
"""

PHASE_ORDER = ["P_GREEN", "P_YELLOW", "CLEAR1", "T_GREEN", "T_YELLOW", "CLEAR2"]
LIGHTS = {  # (luz da via principal, luz da via transversal)
    "P_GREEN": ("VERDE", "VERMELHO"),
    "P_YELLOW": ("AMARELO", "VERMELHO"),
    "CLEAR1": ("VERMELHO", "VERMELHO"),
    "T_GREEN": ("VERMELHO", "VERDE"),
    "T_YELLOW": ("VERMELHO", "AMARELO"),
    "CLEAR2": ("VERMELHO", "VERMELHO"),
}
GREEN_OF = {"P": "P_GREEN", "T": "T_GREEN"}
AXIS_NAME = {"P": "PRINCIPAL", "T": "TRANSVERSAL"}
AXIS_FROM_NAME = {"PRINCIPAL": "P", "TRANSVERSAL": "T"}
DEFAULT_TIMING = {
    "verde_principal_s": 25.0, "verde_transversal_s": 18.0, "amarelo_s": 3.0,
    "entrelinha_s": 2.0, "verde_minimo_s": 8.0, "retencao_max_s": 45.0, "deslocamento_s": 0.0,
}


def validate_timing(t):
    """Valida e normaliza os tempos de fase. Levanta ValueError com mensagem em português."""
    out = {}
    for k, default in DEFAULT_TIMING.items():
        try:
            out[k] = float(t.get(k, default))
        except (TypeError, ValueError):
            raise ValueError(f"Valor inválido para {k}.")
        if out[k] != out[k] or out[k] in (float("inf"), float("-inf")):
            raise ValueError(f"Valor inválido para {k}.")
    if out["amarelo_s"] < 2.0 or out["amarelo_s"] > 6.0:
        raise ValueError("O amarelo deve ficar entre 2 e 6 segundos.")
    if out["entrelinha_s"] < 1.0 or out["entrelinha_s"] > 5.0:
        raise ValueError("A entrelinha (todos vermelhos) deve ficar entre 1 e 5 segundos.")
    if out["verde_minimo_s"] < 4.0:
        raise ValueError("O verde mínimo deve ser de pelo menos 4 segundos.")
    for k in ("verde_principal_s", "verde_transversal_s"):
        if out[k] < out["verde_minimo_s"] or out[k] > 120:
            raise ValueError(f"{k} deve estar entre o verde mínimo e 120 s.")
    if out["retencao_max_s"] < max(out["verde_principal_s"], out["verde_transversal_s"]) or out["retencao_max_s"] > 180:
        raise ValueError("A retenção máxima deve ser maior ou igual aos verdes normais (máx. 180 s).")
    if out["deslocamento_s"] < 0:
        raise ValueError("O deslocamento do ciclo não pode ser negativo.")
    return out


class Intersection:
    """Estado de fases de UM cruzamento. Independente dos demais."""

    def __init__(self, sid, timing, now=0.0, offset_s=None):
        self.sid = sid
        self.t = dict(DEFAULT_TIMING)
        self.t.update(timing or {})
        self.phase = "P_GREEN"
        self.phase_start = now
        self.priority = None            # (axis, w_start, w_end)
        self._lost = False
        self._hold_warned = False
        self._last_tick = now
        self.pending_timing = None
        off = self.t["deslocamento_s"] if offset_s is None else offset_s
        self.set_offset(off, now)

    # ---------------------------------------------------------------- tempos
    def normal_duration(self, phase):
        t = self.t
        return {"P_GREEN": t["verde_principal_s"], "P_YELLOW": t["amarelo_s"], "CLEAR1": t["entrelinha_s"],
                "T_GREEN": t["verde_transversal_s"], "T_YELLOW": t["amarelo_s"], "CLEAR2": t["entrelinha_s"]}[phase]

    @property
    def cycle_s(self):
        return sum(self.normal_duration(p) for p in PHASE_ORDER)

    def set_offset(self, offset_s, now):
        """Posiciona o ciclo como se ele tivesse começado `offset_s` segundos antes de `now`."""
        off = offset_s % self.cycle_s
        i = 0
        while off >= self.normal_duration(PHASE_ORDER[i]):
            off -= self.normal_duration(PHASE_ORDER[i])
            i += 1
        self.phase = PHASE_ORDER[i]
        self.phase_start = now - off
        self._last_tick = now

    def update_timing(self, timing):
        """Novos tempos só entram em vigor no INÍCIO do próximo ciclo (nunca encurta um amarelo em andamento)."""
        keys = [k for k in timing if k != "deslocamento_s"]
        if any(abs(float(timing[k]) - self.t[k]) > 1e-9 for k in keys):
            self.pending_timing = {k: float(timing[k]) for k in keys}

    # ------------------------------------------------------------ prioridade
    def set_priority(self, axis, w_start, w_end, deadline=None):
        """Janela [w_start, w_end] em que a via `axis` precisa estar verde.
        `deadline` = instante limite para o verde ABRIR sem que o veículo precise frear (padrão: w_end).
        É o critério de G5: se a troca segura mais rápida possível não cabe no prazo, a janela está perdida."""
        if axis not in ("P", "T"):
            raise ValueError("eixo inválido")
        if self.priority is None or self.priority[0] != axis:
            self._hold_warned = False
        self.priority = (axis, w_start, w_end, w_end if deadline is None else deadline)

    def clear_priority(self):
        self.priority = None
        self._lost = False
        self._hold_warned = False

    # ------------------------------------------------------------- consultas
    def lights(self):
        return LIGHTS[self.phase]

    def light_for(self, axis_name):
        lp, lt = LIGHTS[self.phase]
        return lp if axis_name in ("PRINCIPAL", "P") else lt

    def green_axis(self):
        return "P" if self.phase == "P_GREEN" else "T" if self.phase == "T_GREEN" else None

    def _planned_end(self):
        """Instante planejado de término da fase atual, dado o estado e a prioridade vigente."""
        ph, start = self.phase, self.phase_start
        normal_end = start + self.normal_duration(ph)
        if ph not in ("P_GREEN", "T_GREEN"):
            return normal_end                       # G2: fases fixas nunca são encurtadas
        axis = self.green_axis()
        min_end = start + self.t["verde_minimo_s"]  # G3
        pr = self.priority
        if pr is None:
            return normal_end
        p_axis, w_start, w_end, _ = pr
        if p_axis == axis:
            wanted = w_end - start
            cap = self.t["retencao_max_s"]          # G4
            if wanted <= cap:
                return max(normal_end, start + wanted)
            return max(normal_end, start + cap) if self._last_tick >= w_start else normal_end
        # prioridade da via oposta: encerra no último momento possível
        tail = self.t["amarelo_s"] + self.t["entrelinha_s"]
        latest_leave = w_start - tail
        return min(normal_end, max(min_end, latest_leave))

    def next_change_in(self, now):
        return max(0.0, self._planned_end() - now)

    def min_time_until_green(self, axis, now):
        """Menor tempo possível, respeitando G1–G4, até a via `axis` abrir o verde."""
        target = GREEN_OF[axis]
        if self.phase == target:
            return 0.0
        elapsed = now - self.phase_start
        if self.phase in ("P_GREEN", "T_GREEN"):
            total = max(0.0, self.t["verde_minimo_s"] - elapsed)
        else:
            total = max(0.0, self.normal_duration(self.phase) - elapsed)
        j = (PHASE_ORDER.index(self.phase) + 1) % 6
        while PHASE_ORDER[j] != target:
            ph = PHASE_ORDER[j]
            # um verde intermediário pode ser cortado assim que atingir o verde mínimo (G3)
            total += self.t["verde_minimo_s"] if ph in ("P_GREEN", "T_GREEN") else self.normal_duration(ph)
            j = (j + 1) % 6
        return total

    # ------------------------------------------------------------------ tick
    def tick(self, now):
        """Avança o estado até `now`. Retorna lista de ocorrências (dicts)."""
        out = []
        for _ in range(8):  # vários passos num tick grande (nunca deveria passar de 2)
            end = self._planned_end()
            if now + 1e-9 < end:
                break
            new_start = max(min(end, now), self._last_tick)
            old = self.phase
            self.phase = PHASE_ORDER[(PHASE_ORDER.index(old) + 1) % 6]
            self.phase_start = new_start
            self._hold_warned = False
            if self.phase == "P_GREEN" and self.pending_timing:
                self.t.update(self.pending_timing)
                self.pending_timing = None
            out.append({"kind": "fase", "sid": self.sid, "de": old, "para": self.phase, "t": new_start,
                        "motivo": "PRIORIDADE" if self.priority else "NORMAL"})
        self._last_tick = now

        pr = self.priority
        if pr:
            axis, w_start, w_end, deadline = pr
            if self.phase == GREEN_OF[axis]:
                self._lost = False
                cap = self.t["retencao_max_s"]
                if (not self._hold_warned and now - self.phase_start >= cap - 1e-6 and now < w_end):
                    self._hold_warned = True
                    out.append({"kind": "retencao_maxima", "sid": self.sid, "t": now, "cap": cap})
            else:
                need = self.min_time_until_green(axis, now)
                lost = now + need > deadline + 1e-9
                if lost and not self._lost:
                    out.append({"kind": "janela_perdida", "sid": self.sid, "t": now, "axis": axis,
                                "faltam_s": round(need, 1), "prazo_em_s": round(deadline - now, 1)})
                self._lost = lost
        return out

    def snapshot(self, now):
        lp, lt = LIGHTS[self.phase]
        pr = self.priority
        if lp != "VERMELHO":
            via = "PRINCIPAL"
        elif lt != "VERMELHO":
            via = "TRANSVERSAL"
        else:
            via = None
        return {
            "fase": self.phase, "luz_principal": lp, "luz_transversal": lt, "via_liberada": via,
            "tempo_na_fase_s": round(now - self.phase_start, 2),
            "proxima_mudanca_s": round(self.next_change_in(now), 2),
            "proxima_fase": PHASE_ORDER[(PHASE_ORDER.index(self.phase) + 1) % 6],
            "prioridade_ativa": pr is not None,
            "prioridade_via": AXIS_NAME[pr[0]] if pr else None,
            "janela_inicio_s": None if not pr else round(pr[1] - now, 2),
            "janela_fim_s": None if not pr else round(pr[2] - now, 2),
            "ciclo_s": round(self.cycle_s, 1),
        }


class PhaseEngine:
    """Um Intersection por cruzamento; cada um funciona de forma independente."""

    def __init__(self, timings, now=0.0, offsets=None):
        offsets = offsets or {}
        self.x = {sid: Intersection(sid, t, now, offsets.get(sid)) for sid, t in timings.items()}

    def tick_all(self, now):
        out = []
        for i in self.x.values():
            out.extend(i.tick(now))
        return out

    def set_priority(self, sid, axis, w_start, w_end, deadline=None):
        self.x[sid].set_priority(axis, w_start, w_end, deadline)

    def clear_priority(self, sid):
        if sid in self.x:
            self.x[sid].clear_priority()

    def light_for(self, sid, axis_name):
        return self.x[sid].light_for(axis_name)

    def snapshot(self, sid, now):
        return self.x[sid].snapshot(now)

    def add(self, sid, timing, now):
        self.x[sid] = Intersection(sid, timing, now)

    def remove(self, sid):
        self.x.pop(sid, None)
