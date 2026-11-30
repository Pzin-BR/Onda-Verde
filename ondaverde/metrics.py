# -*- coding: utf-8 -*-
"""
Métricas — calculadas SOMENTE a partir de simulações realmente executadas (tabelas atendimentos e passagens).
Sem dados, as funções devolvem None/0: nunca um número fictício.

Definições (as mesmas usadas na documentação e nos relatórios):
  tempo total de deslocamento  = duracao_s do atendimento CONCLUÍDO (tempo simulado)
  tempo total parado           = tempo com v < 0,3 m/s retido por semáforo ou parada simulada
  nº de paradas                = vezes em que o veículo parou (v < 0,3 m/s) retido por um semáforo
  espera média por parada      = tempo parado em semáforos / nº de paradas
  espera média por cruzamento  = tempo parado em semáforos / nº de cruzamentos da rota
  onda cumprida (cruzamento)   = passou com luz VERDE e sem parar naquele cruzamento
  janela perdida               = o motor de fases não conseguiu abrir o verde com segurança a tempo
  erro do ETA                  = ETA_real - ETA_previsto, com a previsão feita ~10 s antes da passagem
  redução percentual           = (tempo_SEM - tempo_COM) / tempo_SEM × 100
Atendimentos INTERROMPIDOS não entram nas médias de tempo.
"""
import json
import math

MIN_AMOSTRA = 3


def _std(vals):
    if len(vals) < 2:
        return None
    m = sum(vals) / len(vals)
    return round(math.sqrt(sum((v - m) ** 2 for v in vals) / (len(vals) - 1)), 2)


def _mean(vals, nd=2):
    vals = [v for v in vals if v is not None]
    return round(sum(vals) / len(vals), nd) if vals else None


def _where(rota=None, origem_dado=None, experimento_id=None, alias="a"):
    sql, p = f" WHERE {alias}.status = 'CONCLUIDO' AND {alias}.duracao_s IS NOT NULL", []
    if rota:
        sql += f" AND {alias}.rota_id = ?"
        p.append(rota)
    if origem_dado:
        sql += f" AND {alias}.origem_dado = ?"
        p.append(origem_dado)
    if experimento_id:
        sql += f" AND {alias}.experimento_id = ?"
        p.append(experimento_id)
    return sql, p


def scenario_stats(rows):
    """Estatísticas de um grupo de atendimentos de UM cenário."""
    n = len(rows)
    if not n:
        return None
    tempos = [r["duracao_s"] for r in rows]
    pas = sum(r["passagens_total"] or 0 for r in rows)
    paradas = sum(r["numero_paradas"] or 0 for r in rows)
    esp = sum(r["tempo_parado_semaforo_s"] or 0 for r in rows)
    return {
        "atendimentos": n,
        "tempo_medio_s": round(sum(tempos) / n, 2), "tempo_desvio_s": _std(tempos),
        "tempo_min_s": round(min(tempos), 2), "tempo_max_s": round(max(tempos), 2),
        "tempo_parado_medio_s": _mean([r["tempo_parado_s"] for r in rows]),
        "paradas_total": paradas, "paradas_media": round(paradas / n, 2),
        "espera_media_por_parada_s": round(esp / paradas, 2) if paradas else 0.0,
        "espera_media_por_cruzamento_s": round(esp / pas, 2) if pas else None,
        "velocidade_media_kmh": round(sum(r["velocidade_media_mps"] or 0 for r in rows) / n * 3.6, 1),
        "passagens": pas, "ondas_cumpridas": sum(r["ondas_cumpridas"] or 0 for r in rows),
        "ondas_cumpridas_pct": round(100.0 * sum(r["ondas_cumpridas"] or 0 for r in rows) / pas, 1) if pas else None,
        "janelas_perdidas": sum(r["janelas_perdidas"] or 0 for r in rows),
    }


def eta_error(db, cenario=None, rota=None, origem_dado=None, experimento_id=None):
    sql = ("SELECT p.erro_s, p.erro_abs_s FROM passagens p JOIN atendimentos a ON a.id = p.atendimento_id")
    w, p = _where(rota, origem_dado, experimento_id)
    sql += w + " AND p.erro_s IS NOT NULL"
    if cenario:
        sql += " AND a.cenario = ?"
        p.append(cenario)
    rows = db.query(sql, tuple(p))
    if not rows:
        return {"amostras": 0, "erro_medio_s": None, "erro_absoluto_medio_s": None, "erro_maximo_s": None}
    return {"amostras": len(rows), "erro_medio_s": round(sum(r["erro_s"] for r in rows) / len(rows), 3),
            "erro_absoluto_medio_s": round(sum(r["erro_abs_s"] for r in rows) / len(rows), 3),
            "erro_maximo_s": round(max(r["erro_abs_s"] for r in rows), 3)}


def comparison(db, rota=None, origem_dado=None, experimento_id=None):
    """CENÁRIO A (SEM onda verde) x CENÁRIO B (COM onda verde)."""
    w, p = _where(rota, origem_dado, experimento_id)
    out = {"filtro": {"rota": rota, "origem_dado": origem_dado, "experimento_id": experimento_id}}
    for key, cen in (("sem_onda_verde", "SEM_ONDA_VERDE"), ("com_onda_verde", "COM_ONDA_VERDE")):
        rows = db.query("SELECT * FROM atendimentos a" + w + " AND a.cenario = ?", tuple(p + [cen]))
        out[key] = scenario_stats(rows)
        out[key + "_eta"] = eta_error(db, cen, rota, origem_dado, experimento_id)
    a, b = out["sem_onda_verde"], out["com_onda_verde"]
    out["reducao_percentual"] = out["reducao_tempo_s"] = out["aviso"] = None
    if a and b and a["tempo_medio_s"]:
        out["reducao_tempo_s"] = round(a["tempo_medio_s"] - b["tempo_medio_s"], 2)
        out["reducao_percentual"] = round(100.0 * out["reducao_tempo_s"] / a["tempo_medio_s"], 1)
        menor = min(a["atendimentos"], b["atendimentos"])
        if menor < MIN_AMOSTRA:
            out["aviso"] = (f"Amostra pequena (n={menor} no menor grupo; recomendado ≥ {MIN_AMOSTRA}). "
                            "Não generalize esta redução.")
        if not experimento_id and origem_dado != "EXPERIMENTO":
            out["aviso"] = ((out["aviso"] + " ") if out["aviso"] else "") + (
                "Atendimentos ao vivo não são pareados (cada um começou com os semáforos em fases diferentes); "
                "para uma comparação justa use um experimento.")
    return out


def dashboard(db):
    live = comparison(db, origem_dado="SIMULACAO")
    exp = comparison(db, origem_dado="EXPERIMENTO")
    tot = db.query_one("SELECT COUNT(*) AS n, SUM(status='CONCLUIDO') AS c, SUM(status='INTERROMPIDO') AS i "
                       "FROM atendimentos WHERE origem_dado = 'SIMULACAO'")
    return {"atendimentos_ao_vivo": tot["n"], "concluidos_ao_vivo": tot["c"] or 0, "interrompidos_ao_vivo": tot["i"] or 0,
            "experimentos": db.query_one("SELECT COUNT(*) AS n FROM experimentos WHERE status='CONCLUIDO'")["n"],
            "ao_vivo": live, "experimentos_agregado": exp}


def experiment_detail(db, exp_id):
    e = db.query_one("SELECT * FROM experimentos WHERE id = ?", (exp_id,))
    if not e:
        return None
    ats = db.query("SELECT * FROM atendimentos WHERE experimento_id = ? ORDER BY id", (exp_id,))
    sem = {a["id"]: a for a in ats if a["cenario"] == "SEM_ONDA_VERDE"}
    reps = []
    for b in (a for a in ats if a["cenario"] == "COM_ONDA_VERDE"):
        a = sem.get(b["par_id"])
        if a and a["status"] == "CONCLUIDO" and b["status"] == "CONCLUIDO":
            reps.append({"repeticao": len(reps) + 1, "sem_s": a["duracao_s"], "com_s": b["duracao_s"],
                         "reducao_s": round(a["duracao_s"] - b["duracao_s"], 2),
                         "reducao_pct": round(100 * (a["duracao_s"] - b["duracao_s"]) / a["duracao_s"], 1),
                         "paradas_sem": a["numero_paradas"], "paradas_com": b["numero_paradas"],
                         "parado_sem_s": a["tempo_parado_s"], "parado_com_s": b["tempo_parado_s"],
                         "ondas_com": b["ondas_cumpridas"], "passagens": b["passagens_total"],
                         "janelas_perdidas_com": b["janelas_perdidas"],
                         "atendimento_sem": a["id"], "atendimento_com": b["id"]})
    comp = comparison(db, experimento_id=exp_id)
    pct = [r["reducao_pct"] for r in reps]
    por_sem = db.query(
        "SELECT p.semaforo_id AS sid, a.cenario AS cenario, COUNT(*) AS n, SUM(p.onda_cumprida) AS ok, "
        "AVG(p.espera_s) AS espera FROM passagens p JOIN atendimentos a ON a.id = p.atendimento_id "
        "WHERE a.experimento_id = ? AND a.status = 'CONCLUIDO' GROUP BY p.semaforo_id, a.cenario", (exp_id,))
    return {"experimento": {**e, "resumo_json": None}, "repeticoes": reps, "comparacao": comp,
            "reducao_pareada_media_pct": _mean(pct, 1), "reducao_pareada_desvio_pct": _std(pct),
            "reducao_pareada_min_pct": min(pct) if pct else None, "reducao_pareada_max_pct": max(pct) if pct else None,
            "por_semaforo": por_sem}


def atendimento_detail(db, aid):
    a = db.get_atendimento(aid)
    if not a:
        return None
    return {
        "atendimento": a,
        "passagens": db.query("SELECT * FROM passagens WHERE atendimento_id = ? ORDER BY ordem", (aid,)),
        "telemetria": db.query("SELECT t_s, posicao_m, velocidade_mps, lat, lon, proximo_semaforo, eta_proximo_s "
                               "FROM telemetria WHERE atendimento_id = ? ORDER BY t_s", (aid,)),
        "etas": db.query("SELECT t_s, semaforo_id, eta_s, distancia_m, luz FROM etas WHERE atendimento_id = ? "
                         "ORDER BY t_s LIMIT 3000", (aid,)),
        "mudancas_fase": db.query("SELECT timestamp, t_sim, semaforo_id, fase_anterior, fase_nova, motivo "
                                  "FROM mudancas_fase WHERE atendimento_id = ? ORDER BY id LIMIT 3000", (aid,)),
        "eventos": db.query("SELECT timestamp, t_sim, tipo, severidade, semaforo_id, descricao FROM eventos "
                            "WHERE atendimento_id = ? ORDER BY id LIMIT 3000", (aid,)),
    }
