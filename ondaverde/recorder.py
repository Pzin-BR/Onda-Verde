# -*- coding: utf-8 -*-
"""Registro de tudo que acontece: eventos (banco + barramento em tempo real), mudanças de fase, telemetria."""
import threading
import time
from collections import deque

from .database import now_str


class EventBus:
    """Barramento em memória: guarda os últimos eventos e entrega a cada assinante (SSE) via fila."""

    def __init__(self, maxlen=1000):
        self._lock = threading.Lock()
        self._subs = set()
        self.recent = deque(maxlen=maxlen)

    def publish(self, ev):
        import queue
        with self._lock:
            self.recent.append(ev)
            subs = list(self._subs)
        for q in subs:
            try:
                q.put_nowait(ev)
            except queue.Full:
                pass

    def subscribe(self):
        import queue
        q = queue.Queue(maxsize=2000)
        with self._lock:
            self._subs.add(q)
        return q

    def unsubscribe(self, q):
        with self._lock:
            self._subs.discard(q)


class Recorder:
    """Interface única usada pelo World. Em experimentos, `persist_events=False` e `bus=None`."""

    def __init__(self, db, bus=None, origem_dado="SIMULACAO", persist_events=True, persist_phase=True,
                 persist_eta=True):
        self.db, self.bus = db, bus
        self.origem_dado = origem_dado
        self.persist_events = persist_events
        self.persist_phase = persist_phase
        self.persist_eta = persist_eta
        self.evento_origem = "LIVE" if origem_dado == "SIMULACAO" else "EXPERIMENTO"
        self._tel, self._eta = {}, {}
        self.memory = []          # eventos em memória (útil em testes/experimentos)
        self.keep_memory = False

    def event(self, tipo, descricao, severidade="INFO", t_sim=0.0, semaforo=None, ambulancia=None, atendimento_id=None):
        ev = {"timestamp": now_str(), "t_sim": round(t_sim, 2), "tipo": tipo, "severidade": severidade,
              "semaforo_id": semaforo, "ambulancia": ambulancia, "atendimento_id": atendimento_id,
              "descricao": descricao, "origem": self.evento_origem}
        if self.persist_events:
            ev["id"] = self.db.execute(
                "INSERT INTO eventos(timestamp, t_sim, tipo, severidade, semaforo_id, ambulancia, atendimento_id, "
                "descricao, origem) VALUES(?,?,?,?,?,?,?,?,?)",
                (ev["timestamp"], ev["t_sim"], tipo, severidade, semaforo, ambulancia, atendimento_id, descricao,
                 ev["origem"]))
        if self.keep_memory:
            self.memory.append(ev)
        if self.bus is not None and self.persist_events:
            self.bus.publish(ev)
        return ev

    def phase_change(self, sid, de, para, luz_p, luz_t, motivo, t_sim, atendimento_id=None):
        if self.persist_phase:
            self.db.execute(
                "INSERT INTO mudancas_fase(timestamp, t_sim, semaforo_id, fase_anterior, fase_nova, luz_principal, "
                "luz_transversal, motivo, atendimento_id) VALUES(?,?,?,?,?,?,?,?,?)",
                (now_str(), round(t_sim, 2), sid, de, para, luz_p, luz_t, motivo, atendimento_id))

    def telemetry(self, aid, row):
        self._tel.setdefault(aid, []).append((aid, *row))
        if len(self._tel[aid]) >= 50:
            self.flush(aid)

    def eta(self, aid, row):
        if self.persist_eta:
            self._eta.setdefault(aid, []).append((aid, *row))

    def flush(self, aid):
        tel = self._tel.pop(aid, [])
        if tel:
            self.db.executemany("INSERT INTO telemetria(atendimento_id, t_s, posicao_m, velocidade_mps, lat, lon, "
                                "proximo_semaforo, eta_proximo_s) VALUES(?,?,?,?,?,?,?,?)", tel)
        eta = self._eta.pop(aid, [])
        if eta:
            self.db.executemany("INSERT INTO etas(atendimento_id, t_s, semaforo_id, eta_s, distancia_m, luz) "
                                "VALUES(?,?,?,?,?,?)", eta)

    def passage(self, aid, p):
        self.db.execute(
            "INSERT INTO passagens(atendimento_id, semaforo_id, ordem, t_s, eta_previsto_s, eta_real_s, erro_s, "
            "erro_abs_s, horizonte_s, luz_na_passagem, onda_cumprida, parou, espera_s, janela_perdida, timestamp) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (aid, p["sid"], p["ordem"], round(p["t_s"], 2), p.get("eta_previsto_s"), p.get("eta_real_s"),
             p.get("erro_s"), p.get("erro_abs_s"), p.get("horizonte_s"), p["luz"], int(p["onda_cumprida"]),
             int(p["parou"]), p["espera_s"], int(p.get("janela_perdida", 0)), now_str()))
