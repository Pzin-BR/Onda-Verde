"""Itens 11 e 12 — registro de todos os eventos e persistência após reiniciar."""
from ondaverde import config as C
from ondaverde import seed
from ondaverde.app import create_app
from ondaverde.database import Database
from ondaverde.recorder import EventBus, Recorder
from ondaverde.world import World, WorldError
import pytest

REQUIRED = ["SISTEMA_INICIADO", "AMBULANCIA_CADASTRADA", "ATENDIMENTO_INICIADO", "DESLOCAMENTO_INICIADO", "VELOCIDADE_ALTERADA",
            "PARADA_SIMULADA", "DESLOCAMENTO_PAUSADO", "DESLOCAMENTO_RETOMADO", "ETA_RECALCULADO", "PRIORIDADE_CONCEDIDA",
            "SEMAFORO_VERDE", "SEMAFORO_AMARELO", "SEMAFORO_VERMELHO", "PASSAGEM", "PRIORIDADE_ENCERRADA",
            "ATENDIMENTO_CONCLUIDO", "SISTEMA_NORMAL", "JANELA_PERDIDA", "ERRO"]


def test_todos_os_tipos_de_evento_do_enunciado_sao_gerados_e_persistidos(tmp_path):
    app = create_app(str(tmp_path / "e.db"), start_runner=False, secret="x")
    c = app.test_client(); H = {"X-Requested-With": "ondaverde"}
    c.post("/api/auth/login", json={"tipo": "ADMIN", "usuario": "admin", "senha": "admin123"}, headers=H)
    ctx = app.extensions["ov"]; w = ctx.world
    c.post("/api/ambulancias", json={"codigo": "AMB-77", "nome": "T", "pin": "7777"}, headers=H)       # AMBULANCIA_CADASTRADA
    # janela perdida garantida: S1 recém-aberto para a via oposta com a ambulância colada nele
    for s in w.engine.x.values():
        s.phase, s.phase_start = "P_GREEN", w.t
    aid = w.start_atendimento("AMB-01", "ROTA_A")
    x = w.engine.x["S1"]; x.phase, x.phase_start = "T_GREEN", w.t
    v = w.vehicles["AMB-01"]; v.s, v.v = v.geo.stops[0]["s"] - C.STOP_LINE_M - 4, 16.0
    for _ in range(30):
        w.step(0.1)
    w.set_speed("AMB-01", 50)
    c.post(f"/api/atendimentos/{aid}/parada", json={"duracao_s": 3}, headers=H)
    c.post(f"/api/atendimentos/{aid}/pausar", headers=H); w.step(0.1)
    c.post(f"/api/atendimentos/{aid}/retomar", headers=H)
    while w.vehicles and w.t < 800:
        w.step(0.1)
    w.emit("ERRO", "falha simulada para o teste", "ERRO")
    tipos = {e["tipo"] for e in ctx.db.query("SELECT tipo FROM eventos")}
    faltando = [t for t in REQUIRED if t not in tipos]
    assert not faltando, faltando
    for e in ctx.db.query("SELECT * FROM eventos LIMIT 200"):                       # horário, identificação, descrição e severidade
        assert e["timestamp"] and e["tipo"] and e["descricao"] and e["severidade"] in ("INFO", "SUCESSO", "ALERTA", "ERRO")
    assert ctx.db.query_one("SELECT COUNT(*) n FROM mudancas_fase")["n"] > 0
    assert ctx.db.query_one("SELECT COUNT(*) n FROM telemetria WHERE atendimento_id=?", (aid,))["n"] > 20
    assert ctx.db.query_one("SELECT COUNT(*) n FROM etas WHERE atendimento_id=?", (aid,))["n"] > 20
    assert ctx.db.query_one("SELECT COUNT(*) n FROM passagens WHERE atendimento_id=?", (aid,))["n"] == len(ctx.db.get_rota("ROTA_A")["paradas"])


def test_dados_persistem_apos_reiniciar_o_servidor(tmp_path):
    path = str(tmp_path / "p.db")
    app = create_app(path, start_runner=False, secret="x")
    c = app.test_client(); H = {"X-Requested-With": "ondaverde"}
    c.post("/api/auth/login", json={"tipo": "ADMIN", "usuario": "admin", "senha": "admin123"}, headers=H)
    c.post("/api/ambulancias", json={"codigo": "AMB-55", "nome": "Persistente", "pin": "5555"}, headers=H)
    c.post("/api/semaforos", json={"lat": -31.33, "lon": -54.1, "via_principal": "A", "via_transversal": "B"}, headers=H)
    w = app.extensions["ov"].world
    aid = w.start_atendimento("AMB-55", "ROTA_C")
    while w.vehicles:
        w.step(0.1)
    antes = app.extensions["ov"].db.get_atendimento(aid)
    n_ev = app.extensions["ov"].db.query_one("SELECT COUNT(*) n FROM eventos")["n"]
    app.extensions["ov"].db.close()

    app2 = create_app(path, start_runner=False, secret="x")                           # "reinício"
    db2 = app2.extensions["ov"].db
    assert db2.get_ambulancia("AMB-55")["nome"] == "Persistente"
    assert db2.get_semaforo("S11") is not None
    assert db2.get_atendimento(aid)["duracao_s"] == antes["duracao_s"]
    assert db2.query_one("SELECT COUNT(*) n FROM eventos")["n"] >= n_ev
    assert db2.query_one("SELECT COUNT(*) n FROM passagens WHERE atendimento_id=?", (aid,))["n"] == len(db2.get_rota("ROTA_C")["paradas"])
    # não recria os dados de demonstração por cima
    assert db2.query_one("SELECT COUNT(*) n FROM ambulancias WHERE codigo='AMB-01'")["n"] == 1
    assert app2.extensions["ov"].world.event_count == db2.query_one("SELECT COUNT(*) n FROM eventos WHERE origem='LIVE'")["n"]


def test_atendimento_em_andamento_quando_o_servidor_cai_vira_interrompido(tmp_path):
    path = str(tmp_path / "o.db")
    app = create_app(path, start_runner=False, secret="x")
    app.extensions["ov"].world.start_atendimento("AMB-01", "ROTA_A")
    app.extensions["ov"].db.close()
    db2 = create_app(path, start_runner=False, secret="x").extensions["ov"].db
    assert db2.get_atendimento(1)["status"] == "INTERROMPIDO"


def test_dados_de_demonstracao_sao_marcados_e_nao_ha_resultados_prefabricados(db):
    assert all(a["demo"] == 1 for a in db.list_ambulancias())
    assert all(s["demo"] == 1 for s in db.list_semaforos())
    assert db.query_one("SELECT COUNT(*) n FROM atendimentos")["n"] == 0
    assert db.query_one("SELECT COUNT(*) n FROM passagens")["n"] == 0
    from ondaverde import metrics
    c = metrics.comparison(db)
    assert c["sem_onda_verde"] is None and c["com_onda_verde"] is None and c["reducao_percentual"] is None


def test_sem_nenhuma_dependencia_de_hardware_no_codigo():
    import os, re
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    proibidos = re.compile(r"esp32|arduino|rfid|mfrc522|encoder|ssid|\.ino\b|requests\.post\(.*http", re.I)
    achados = []
    for base, _, files in os.walk(root):
        if any(p in base for p in ("vendor", "__pycache__", ".git", ".venv", "data", ".pytest_cache", "docs")):
            continue
        for f in files:
            if f.endswith((".py", ".js", ".html", ".css")) and f != "test_events_persistence.py":
                txt = open(os.path.join(base, f), encoding="utf-8").read()
                for m in proibidos.finditer(txt):
                    linha = txt[:m.start()].count("\n") + 1
                    ctxt = txt.splitlines()[linha - 1]
                    if ("substitui a identificação por RFID" in ctxt or "sem RFID" in ctxt
                            or "sem hardware" in ctxt or "implementação Arduino poderá substituir esta classe" in ctxt):
                        continue
                    achados.append((f, linha, ctxt.strip()[:90]))
    assert not achados, achados
