"""Item 15 — comparação COM x SEM; métricas calculadas só de simulações reais; relatórios."""
import io
import json

import pytest

from conftest import H
from ondaverde import experiments, metrics, reports


@pytest.fixture
def exp(db):
    return experiments.start(db, "ROTA_A", repeticoes=8, semente=11, velocidade_kmh=60, sync=True)


def test_experimento_pareado_com_onda_verde_e_mais_rapido(db, exp):
    d = metrics.experiment_detail(db, exp)
    a, b = d["comparacao"]["sem_onda_verde"], d["comparacao"]["com_onda_verde"]
    assert a["atendimentos"] == b["atendimentos"] == 8
    assert b["tempo_medio_s"] < a["tempo_medio_s"]
    assert b["paradas_media"] < a["paradas_media"] and b["tempo_parado_medio_s"] < a["tempo_parado_medio_s"]
    assert b["ondas_cumpridas_pct"] > a["ondas_cumpridas_pct"] and b["ondas_cumpridas_pct"] >= 95
    assert 5 < d["comparacao"]["reducao_percentual"] < 60
    assert all(r["com_s"] <= r["sem_s"] + 1.0 for r in d["repeticoes"])             # pareado: mesma condição inicial
    assert len(d["repeticoes"]) == 8


def test_metricas_recalculadas_do_banco_batem_com_os_atendimentos(db, exp):
    rows = db.query("SELECT * FROM atendimentos WHERE experimento_id=? AND cenario='SEM_ONDA_VERDE'", (exp,))
    esperado = sum(r["duracao_s"] for r in rows) / len(rows)
    c = metrics.comparison(db, experimento_id=exp)
    assert c["sem_onda_verde"]["tempo_medio_s"] == pytest.approx(esperado, abs=0.01)
    pas = db.query_one("SELECT COUNT(*) n, SUM(onda_cumprida) ok FROM passagens p JOIN atendimentos a ON a.id=p.atendimento_id "
                       "WHERE a.experimento_id=? AND a.cenario='COM_ONDA_VERDE'", (exp,))
    assert c["com_onda_verde"]["passagens"] == pas["n"] and c["com_onda_verde"]["ondas_cumpridas"] == pas["ok"]
    assert c["com_onda_verde_eta"]["amostras"] > 0 and c["com_onda_verde_eta"]["erro_absoluto_medio_s"] < 2.0


def test_experimento_e_reprodutivel_pela_semente(db):
    e1 = experiments.start(db, "ROTA_B", 4, 5, 60, sync=True)
    e2 = experiments.start(db, "ROTA_B", 4, 5, 60, sync=True)
    e3 = experiments.start(db, "ROTA_B", 4, 6, 60, sync=True)
    t = lambda e: [(r["sem_s"], r["com_s"]) for r in metrics.experiment_detail(db, e)["repeticoes"]]
    assert t(e1) == t(e2) and t(e1) != t(e3)


def test_experimento_nao_polui_o_feed_nem_os_numeros_ao_vivo(db, exp):
    assert db.query_one("SELECT COUNT(*) n FROM eventos WHERE origem='LIVE'")["n"] == 0
    assert metrics.dashboard(db)["atendimentos_ao_vivo"] == 0
    assert metrics.comparison(db, origem_dado="SIMULACAO")["sem_onda_verde"] is None


def test_atendimento_interrompido_nao_entra_nas_medias(db, make_world):
    w = make_world(); w.start_atendimento("AMB-01", "ROTA_A", "SEM_ONDA_VERDE")
    for _ in range(100):
        w.step(0.1)
    w.finish("AMB-01")
    assert db.get_atendimento(1)["status"] == "INTERROMPIDO"
    assert metrics.comparison(db)["sem_onda_verde"] is None


def test_comparacao_ao_vivo_avisa_que_nao_e_pareada_e_amostra_pequena(db, make_world):
    for cen in ("SEM_ONDA_VERDE", "COM_ONDA_VERDE"):
        w = make_world(); w.start_atendimento("AMB-01", "ROTA_C", cen)
        while w.vehicles:
            w.step(0.1)
    c = metrics.comparison(db, origem_dado="SIMULACAO")
    assert c["reducao_percentual"] is not None and "pareados" in c["aviso"] and "Amostra pequena" in c["aviso"]


def test_experimento_validacoes(db):
    from ondaverde.world import WorldError
    for kw in ({"rota_id": "XXX"}, {"repeticoes": 0}, {"repeticoes": 1000}, {"velocidade_kmh": 3}, {"repeticoes": "abc"}):
        args = {"rota_id": "ROTA_A", "repeticoes": 2, "semente": 1, "velocidade_kmh": 60, **kw}
        with pytest.raises(WorldError):
            experiments.start(db, sync=True, **args)


def test_api_experimento_e_relatorios(admin, ctx):
    r = admin.post("/api/experimentos", json={"rota_id": "ROTA_C", "repeticoes": 3, "semente": 3}, headers=H)
    assert r.status_code == 202
    eid = r.json["id"]
    import time
    for _ in range(100):
        e = [x for x in admin.get("/api/experimentos").json if x["id"] == eid][0]
        if e["status"] != "EXECUTANDO":
            break
        time.sleep(0.1)
    assert e["status"] == "CONCLUIDO" and e["resumo"]["reducao_percentual"] is not None
    det = admin.get(f"/api/experimentos/{eid}").json
    assert len(det["repeticoes"]) == 3 and det["por_semaforo"]
    csv_ = admin.get(f"/api/relatorios/experimento/{eid}.csv")
    assert csv_.status_code == 200 and "text/csv" in csv_.content_type and "Redução percentual" in csv_.data.decode("utf-8-sig")
    pdf = admin.get(f"/api/relatorios/experimento/{eid}.pdf")
    assert pdf.status_code == 200 and pdf.data[:5] == b"%PDF-" and len(pdf.data) > 5000
    for fmt, magic in (("csv", None), ("pdf", b"%PDF-")):
        g = admin.get(f"/api/relatorios/geral.{fmt}?origem_dado=EXPERIMENTO")
        assert g.status_code == 200 and (magic is None or g.data[:5] == magic)
    aid = det["repeticoes"][0]["atendimento_com"]
    assert admin.get(f"/api/relatorios/atendimento/{aid}.pdf").data[:5] == b"%PDF-"
    c = admin.get(f"/api/relatorios/atendimento/{aid}.csv").data.decode("utf-8-sig")
    assert "PASSAGENS" in c and "TELEMETRIA" in c
    assert admin.get("/api/relatorios/geral.xml").status_code == 404
    assert admin.get("/api/relatorios/experimento/9999.csv").status_code == 404


def test_pdf_vazio_nao_quebra(db):
    assert reports.geral_pdf(db)[:5] == b"%PDF-"
    assert "Indicador" in reports.geral_csv(db)


def test_historico_detalhe_tem_posicao_velocidade_etas_e_passagens(admin, ctx):
    admin.post("/api/atendimentos", json={"ambulancia": "AMB-01", "rota_id": "ROTA_A"}, headers=H)
    while ctx.world.vehicles:
        ctx.world.step(0.1)
    d = admin.get("/api/atendimentos/1").json
    assert d["atendimento"]["status"] == "CONCLUIDO" and len(d["passagens"]) == 6
    assert len(d["telemetria"]) > 100 and d["etas"] and d["mudancas_fase"] and d["eventos"]
    assert {"posicao_m", "velocidade_mps", "lat", "lon"} <= set(d["telemetria"][0])
    assert d["passagens"][0]["erro_s"] is not None
    lst = admin.get("/api/atendimentos?status=CONCLUIDO&cenario=COM_ONDA_VERDE").json
    assert len(lst) == 1 and admin.get("/api/atendimentos?cenario=SEM_ONDA_VERDE").json == []
