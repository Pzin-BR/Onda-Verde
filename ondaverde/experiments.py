# -*- coding: utf-8 -*-
"""
Experimento comparativo COM x SEM onda verde.

Para cada repetição k, sorteia (com semente reprodutível) a fase inicial de cada semáforo e executa a MESMA
rota duas vezes a partir do MESMO estado inicial dos semáforos:
    cenário A — SEM onda verde: a ambulância só obedece ao ciclo normal;
    cenário B — COM onda verde: o planejador coordena os semáforos.
Como as condições iniciais são idênticas, a diferença de tempo é atribuível ao algoritmo (comparação pareada).
Roda em tempo simulado acelerado (sem esperar), usando exatamente o mesmo código do modo ao vivo.
"""
import json
import random
import threading

from . import config as C
from .metrics import experiment_detail
from .recorder import Recorder
from .world import World, WorldError

MAX_REPS = 100


def validate(db, rota_id, repeticoes, semente, velocidade_kmh, ambulancia):
    if not db.get_rota(rota_id):
        raise WorldError(f"Rota {rota_id} inexistente.", 404)
    try:
        repeticoes = int(repeticoes)
        semente = int(semente)
        velocidade_kmh = float(velocidade_kmh)
    except (TypeError, ValueError):
        raise WorldError("Parâmetros do experimento inválidos.")
    if not 1 <= repeticoes <= MAX_REPS:
        raise WorldError(f"O número de repetições deve ficar entre 1 e {MAX_REPS}.")
    if not C.MIN_CRUISE_KMH <= velocidade_kmh <= C.MAX_CRUISE_KMH:
        raise WorldError("Velocidade fora do intervalo permitido.")
    if not db.get_ambulancia(ambulancia):
        raise WorldError(f"Ambulância {ambulancia} não cadastrada.", 404)
    return repeticoes, semente, velocidade_kmh


def create(db, rota_id, repeticoes=10, semente=2026, velocidade_kmh=C.DEFAULT_CRUISE_KMH, ambulancia=None):
    ambulancia = ambulancia or (db.list_ambulancias() or [{}])[0].get("codigo")
    if not ambulancia:
        raise WorldError("Cadastre uma ambulância antes de executar experimentos.")
    if db.query_one("SELECT 1 FROM experimentos WHERE status = 'EXECUTANDO'"):
        raise WorldError("Já existe um experimento em execução. Aguarde a conclusão.", 409)
    repeticoes, semente, velocidade_kmh = validate(db, rota_id, repeticoes, semente, velocidade_kmh, ambulancia)
    from .database import now_str
    eid = db.execute("INSERT INTO experimentos(criado_em, rota_id, repeticoes, semente, velocidade_kmh, status) "
                     "VALUES(?,?,?,?,?, 'EXECUTANDO')", (now_str(), rota_id, repeticoes, semente, velocidade_kmh))
    return eid, ambulancia


def run(db, eid, ambulancia):
    e = db.query_one("SELECT * FROM experimentos WHERE id = ?", (eid,))
    try:
        sems = [s["id"] for s in db.list_semaforos()]
        for k in range(e["repeticoes"]):
            rng = random.Random(e["semente"] + k)
            offsets = {sid: rng.uniform(0, 60) for sid in sems}
            par = None
            for cen in ("SEM_ONDA_VERDE", "COM_ONDA_VERDE"):
                rec = Recorder(db, None, "EXPERIMENTO", persist_events=False, persist_phase=False, persist_eta=False)
                w = World(db, rec, offsets=offsets)
                aid = w.start_atendimento(ambulancia, e["rota_id"], cen, "ALTA", e["velocidade_kmh"],
                                          iniciado_por="experimento", par_id=par, experimento_id=eid)
                par = aid if cen == "SEM_ONDA_VERDE" else par
                w.run_until_idle(max_s=1800)
            db.execute("UPDATE experimentos SET progresso = ? WHERE id = ?", (k + 1, eid))
        db.execute("UPDATE experimentos SET status = 'CONCLUIDO', resumo_json = ? WHERE id = ?",
                   (json.dumps(_resumo(db, eid)), eid))
    except Exception as ex:                                  # nunca deixar o experimento "executando" para sempre
        db.execute("UPDATE experimentos SET status = 'FALHOU', resumo_json = ? WHERE id = ?",
                   (json.dumps({"erro": str(ex)}), eid))


def _resumo(db, eid):
    d = experiment_detail(db, eid)
    c = d["comparacao"]
    return {"reducao_percentual": c["reducao_percentual"], "reducao_pareada_media_pct": d["reducao_pareada_media_pct"],
            "tempo_sem_s": c["sem_onda_verde"]["tempo_medio_s"] if c["sem_onda_verde"] else None,
            "tempo_com_s": c["com_onda_verde"]["tempo_medio_s"] if c["com_onda_verde"] else None}


def start(db, rota_id, repeticoes=10, semente=2026, velocidade_kmh=C.DEFAULT_CRUISE_KMH, ambulancia=None, sync=False):
    eid, amb = create(db, rota_id, repeticoes, semente, velocidade_kmh, ambulancia)
    if sync:
        run(db, eid, amb)
    else:
        threading.Thread(target=run, args=(db, eid, amb), daemon=True, name=f"experimento-{eid}").start()
    return eid
