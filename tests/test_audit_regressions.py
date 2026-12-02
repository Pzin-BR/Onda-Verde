"""Regressões dos defeitos encontrados na auditoria da V6 (cada teste falhava ANTES da correção)."""
import random

import pytest

from ondaverde import config as C
from conftest import H, types
from ondaverde.geo import RouteGeometry
from ondaverde.vehicle import Vehicle

ROUTE = {"id": "T", "nome": "T", "origem": {"id": "O", "nome": "O", "lat": 0, "lon": 0},
         "destino": {"id": "D", "nome": "D", "lat": 0, "lon": 0.01}, "distancia_final_m": 200,
         "paradas": [{"semaforo_id": "S1", "nome": "S1", "via": "PRINCIPAL", "distancia_anterior_m": 300, "lat": 0, "lon": 0.004}]}
LINE = 300 - 8


def car(s, v, kmh=60):
    c = Vehicle("A", RouteGeometry(ROUTE), "SEM_ONDA_VERDE", cruise_kmh=kmh)
    c.s, c.v = s, v
    return c


# ---- BUG: pausar/parada simulada na aproximação do vermelho fazia o veículo ultrapassar a faixa de retenção
@pytest.mark.parametrize("dist", [25, 30, 40, 55])
@pytest.mark.parametrize("acao", ["pausar", "parada"])
def test_pausa_ou_parada_na_aproximacao_do_vermelho_nao_fura_a_faixa(dist, acao):
    v = car(LINE - dist, 16.6)
    t = 0.0
    if acao == "pausar":
        v.pause()
    else:
        v.simulate_stop(200, t)
    for _ in range(500):
        v.step(0.1, t, lambda *a: "VERMELHO")
        t += 0.1
    assert v.s <= LINE + 1e-6 and not v.passagens and v.v == 0          # 25 m a 60 km/h ainda dá para parar frenando no limite


@pytest.mark.parametrize("dist", [10, 18])
def test_sem_distancia_de_frenagem_e_registrado_como_inevitavel_e_freia_no_limite(dist):
    inicio = LINE - dist
    v = car(inicio, 16.6)
    v.pause()
    t = 0.0
    for _ in range(300):
        v.step(0.1, t, lambda *a: "VERMELHO")
        t += 0.1
    assert v.stats["vermelho_forcado"] == 1                               # sinalizado como fisicamente inevitável
    assert v.v == 0 and v.s - inicio <= 16.6 ** 2 / (2 * 6.0) + 0.5        # freou no limite (6 m/s²), não a 3 m/s²
    assert v.s > LINE                                                      # (já estava dentro da zona sem poder parar antes)
    for p in v.passagens:                                                  # se chegou a registrar passagem, é marcada
        assert p["inevitavel"] and p["luz"] == "VERMELHO"


# ---- critério correto de infração: a luz vale na FAIXA de retenção, não no centro do cruzamento
def test_luz_da_passagem_e_a_da_faixa_nao_a_do_centro():
    v = car(0, 0, 30)
    for i in range(2000):
        v.step(0.1, i * 0.1, lambda sid, via: "VERDE" if v.s < LINE + 1.0 else "VERMELHO")   # fecha logo após a faixa
        if v.passagens:
            break
    assert v.passagens[0]["luz"] == "VERDE" and v.passagens[0]["onda_cumprida"]


def test_amarelo_na_zona_de_dilema_a_90kmh_para_quando_da_para_frear_no_limite():
    """90 m da faixa a 90 km/h com amarelo de 3 s: levaria 3,6 s para chegar (o amarelo acaba antes) e o conforto pede
    104 m, mas frenando no limite bastam 52 m. O motorista deve PARAR; antes, atravessava e entrava no vermelho."""
    v = car(LINE - 90, 25.0, 90)
    t = 0.0
    for _ in range(400):
        v.step(0.1, t, lambda *a: "AMARELO" if t < 3.0 else "VERMELHO" if t < 20 else "VERDE")
        t += 0.1
    assert v.stats["vermelho_forcado"] == 0
    p = v.passagens[0]
    assert p["luz"] == "VERDE" and p["parou"] and p["t"] > 20                # esperou o verde, não furou o vermelho


def test_pausado_na_aproximacao_freia_no_limite_e_nao_no_conforto():
    """O defeito original: com alvo 0 (pausa) o veículo freava a 3 m/s² e passava da faixa quando 6 m/s² bastava."""
    v = car(LINE - 30, 16.6)
    v.pause()
    t = 0.0
    for _ in range(300):
        v.step(0.1, t, lambda *a: "VERMELHO")
        t += 0.1
    assert v.s <= LINE and v.s > LINE - 8                                    # parou perto da faixa (freou forte), antes dela


# ---- BUG: "janela perdida" só era declarada se o verde não abrisse antes do FIM da janela larga
def test_toda_passagem_sem_onda_tem_janela_perdida_declarada(db, make_world):
    """Propriedade plano↔execução: sem perturbação do operador, se a ambulância precisou parar num cruzamento COM onda
    verde, o sistema tinha declarado janela perdida ali. (Antes: 1 % das passagens ficavam sem explicação.)"""
    sids = [s["id"] for s in db.list_semaforos()]
    total = sem_explicacao = declaradas = 0
    route_ids = ("ROTA_A", "ROTA_B", "ROTA_C")
    esperado = sum(len(db.get_rota(route_ids[k % 3])["paradas"]) for k in range(25))
    for k in range(25):
        rng = random.Random(5000 + k)
        w = make_world({s: rng.uniform(0, 60) for s in sids})
        aid = w.start_atendimento("AMB-01", route_ids[k % 3], "COM_ONDA_VERDE", "ALTA", (40, 60, 80)[k % 3])
        w.run_until_idle()
        for p in db.query("SELECT * FROM passagens WHERE atendimento_id=?", (aid,)):
            total += 1
            if not p["onda_cumprida"]:
                declaradas += 1
                if not p["janela_perdida"]:
                    sem_explicacao += 1
    assert total == esperado and sem_explicacao == 0


def test_caso_reproduzivel_verde_minimo_impede_a_onda_e_a_janela_perdida_e_declarada(db, make_world):
    w = make_world({s["id"]: 0.0 for s in db.list_semaforos()})
    aid = w.start_atendimento("AMB-01", "ROTA_A", "COM_ONDA_VERDE", "ALTA", 40)
    stop = w.vehicles["AMB-01"].geo.stops[0]
    x = w.engine.x[stop["id"]]
    x.phase, x.phase_start = "T_GREEN", w.t
    v = w.vehicles["AMB-01"]
    v.s, v.v, v.next_idx = stop["s"] - C.STOP_LINE_M - 30, 10.0, 0
    w.run_until_idle()
    p = db.query_one("SELECT * FROM passagens WHERE atendimento_id=? AND semaforo_id=?", (aid, stop["id"]))
    assert p["parou"] and p["luz_na_passagem"] == "VERDE" and p["janela_perdida"] == 1
    ev = [e for e in types(w, "JANELA_PERDIDA") if e["semaforo_id"] == stop["id"]]
    assert ev and ev[0]["ambulancia"] == "AMB-01" and "não foi forçado" in ev[0]["descricao"]


def test_prazo_da_onda_verde_e_quando_a_ambulancia_chega_a_120m(db, make_world):
    w = make_world({s["id"]: 0.0 for s in db.list_semaforos()})
    w.start_atendimento("AMB-01", "ROTA_A", "COM_ONDA_VERDE")
    v = w.vehicles["AMB-01"]
    stop = v.geo.stops[0]
    v.s = stop["s"] - 300
    v.v = 60 / 3.6
    target_phase = "P_GREEN" if stop["via"] == "PRINCIPAL" else "T_GREEN"
    opposing_phase = "T_GREEN" if target_phase == "P_GREEN" else "P_GREEN"
    x = w.engine.x[stop["id"]]
    x.phase = opposing_phase
    x.phase_start = w.t - 5

    w.planner.update(w.t)

    priority = x.priority
    eta_to_120m = v.eta_to(stop["s"] - 120, w.t)
    assert priority[1] == pytest.approx(w.t + eta_to_120m)
    assert priority[3] == pytest.approx(w.t + eta_to_120m)

    for _ in range(120):
        previous_phase = x.phase
        w.step(0.1)
        if x.phase == target_phase and previous_phase != target_phase:
            assert stop["s"] - v.s >= 100
            break
    else:
        pytest.fail("A via prioritária não abriu dentro do prazo")


# ---- novos eventos exigidos pela central
def test_eventos_de_solicitacao_parada_retomada_posicao_e_vermelho_inevitavel(db, make_world):
    off = {s["id"]: 0.0 for s in db.list_semaforos()}
    off["S1"] = 25.0
    w = make_world(off)
    w.start_atendimento("AMB-01", "ROTA_A", "SEM_ONDA_VERDE")             # S1 fecha: tem de parar
    while w.vehicles:
        w.step(0.1)
    tipos = [e["tipo"] for e in w.rec.memory]
    assert "AMBULANCIA_PAROU" in tipos and "AMBULANCIA_RETOMOU" in tipos
    assert tipos.index("AMBULANCIA_PAROU") < tipos.index("AMBULANCIA_RETOMOU")
    pos = types(w, "POSICAO_ATUALIZADA")
    assert 8 <= len(pos) <= 40 and all("km/h" in e["descricao"] for e in pos)
    w2 = make_world({s["id"]: 0.0 for s in db.list_semaforos()})
    w2.start_atendimento("AMB-02", "ROTA_C", "COM_ONDA_VERDE")
    for _ in range(5):
        w2.step(0.1)
    sol = types(w2, "PRIORIDADE_SOLICITADA")
    assert sol and [e["tipo"] for e in w2.rec.memory].index("PRIORIDADE_SOLICITADA") < [e["tipo"] for e in w2.rec.memory].index("PRIORIDADE_CONCEDIDA")
    # vermelho inevitável vira ERRO e conta nos alertas
    w3 = make_world({s["id"]: 0.0 for s in db.list_semaforos()})
    w3.start_atendimento("AMB-01", "ROTA_A", "SEM_ONDA_VERDE")
    v = w3.vehicles["AMB-01"]
    stop = v.geo.stops[0]
    x = w3.engine.x[stop["id"]]; x.phase, x.phase_start = "T_GREEN", w3.t
    v.s, v.v = stop["s"] - C.STOP_LINE_M - 4, 16.0                         # 4 m da faixa a 58 km/h
    while w3.vehicles:
        w3.step(0.1)
    erro = [e for e in types(w3, "PASSAGEM") if e["severidade"] == "ERRO"]
    assert erro and "INFRAÇÃO" in erro[0]["descricao"] and w3.alert_count >= 1
    assert w3.snapshot()["contagens"]["alertas"] == w3.alert_count


def test_painel_da_ambulancia_e_central_recebem_os_mesmos_dados(app, admin, ctx):
    from conftest import crew
    aid = ctx.world.start_atendimento("AMB-01", "ROTA_A")
    for _ in range(150):
        ctx.world.step(0.1)
    a_central = [a for a in admin.get("/api/estado").json["ambulancias"] if a["codigo"] == "AMB-01"][0]
    a_painel = crew(app).get("/api/estado").json["ambulancias"][0]
    assert a_central == a_painel                                              # mesma versão do mundo, mesmos números


def test_filtro_de_severidade_multipla(admin, ctx):
    ctx.world.emit("ERRO", "x", "ERRO"); ctx.world.emit("PASSAGEM", "y", "ALERTA"); ctx.world.emit("PASSAGEM", "z", "INFO")
    sev = {e["severidade"] for e in admin.get("/api/eventos?severidade=ALERTA,ERRO").json["eventos"]}
    assert sev == {"ALERTA", "ERRO"}


# ---- banco: experimentos órfãos, retenção e migração sem perda
def test_experimento_preso_em_executando_e_marcado_ao_reiniciar_e_so_um_por_vez(tmp_path):
    from ondaverde.app import create_app
    from ondaverde.world import WorldError
    from ondaverde import experiments
    path = str(tmp_path / "x.db")
    a = create_app(path, start_runner=False, secret="x")
    db = a.extensions["ov"].db
    eid = db.execute("INSERT INTO experimentos(criado_em, rota_id, repeticoes, semente, velocidade_kmh, status) VALUES('x','ROTA_A',3,1,60,'EXECUTANDO')")
    with pytest.raises(WorldError) as e:
        experiments.start(db, "ROTA_A", 2, 1, 60, sync=True)
    assert e.value.code == 409
    db.close()
    db2 = create_app(path, start_runner=False, secret="x").extensions["ov"].db
    assert db2.query_one("SELECT status FROM experimentos WHERE id=?", (eid,))["status"] == "FALHOU"


def test_reiniciar_nao_apaga_historico_antigo_por_padrao(tmp_path, monkeypatch):
    from ondaverde import config as C
    from ondaverde.app import create_app
    path = str(tmp_path / "r.db")
    a = create_app(path, start_runner=False, secret="x")
    db = a.extensions["ov"].db
    db.execute("INSERT INTO eventos(timestamp,tipo,severidade,descricao) VALUES('2020-01-01 00:00:00','SEMAFORO_VERDE','INFO','antigo')")
    db.execute("INSERT INTO mudancas_fase(timestamp,semaforo_id,fase_nova) VALUES('2020-01-01 00:00:00','S1','P_GREEN')")
    db.close()
    assert C.IDLE_RETENTION_DAYS == 0
    d2 = create_app(path, start_runner=False, secret="x").extensions["ov"].db
    assert d2.query_one("SELECT COUNT(*) n FROM eventos WHERE descricao='antigo'")["n"] == 1
    assert d2.query_one("SELECT COUNT(*) n FROM mudancas_fase WHERE timestamp LIKE '2020%'")["n"] == 1
    d2.purge_idle(7)                                                           # retenção só se for pedida explicitamente
    assert d2.query_one("SELECT COUNT(*) n FROM eventos WHERE descricao='antigo'")["n"] == 0


def test_migracao_de_banco_da_v6_preserva_dados_e_acrescenta_georef(tmp_path):
    import sqlite3
    from ondaverde import database
    path = str(tmp_path / "v6.db")
    antigo = database.SCHEMA.replace(", georef TEXT DEFAULT 'FICTICIO'", "")      # esquema sem a coluna nova
    assert "georef" not in antigo
    con = sqlite3.connect(path)
    con.executescript(antigo)
    con.execute("INSERT INTO meta VALUES('schema_version','1')")
    con.execute("INSERT INTO semaforos(id,nome,lat,lon) VALUES('S1','S1',-31.33,-54.1)")
    con.execute("INSERT INTO locais(id,nome,lat,lon) VALUES('L1','Base',-31.33,-54.1)")
    con.execute("INSERT INTO atendimentos(ambulancia,inicio,status) VALUES('AMB-01','2026-11-01 10:00:00','CONCLUIDO')")
    con.commit(); con.close()
    db = database.Database(path)
    assert db.get_semaforo("S1")["georef"] == "FICTICIO" and db.get_local("L1")["georef"] == "FICTICIO"
    assert db.query_one("SELECT COUNT(*) n FROM atendimentos")["n"] == 1
    assert db.query_one("SELECT valor FROM meta WHERE chave='schema_version'")["valor"] == str(database.SCHEMA_VERSION)
    database.Database(path)                                                    # reabrir é idempotente


# ---- proveniência: real x fictício
def test_georreferencia_real_x_ficticia(admin, ctx):
    assert all(s["georef"] == "APROXIMADO" for s in admin.get("/api/semaforos").json)
    assert all(r["georef"] == "APROXIMADO" for r in admin.get("/api/rotas").json)
    assert all(s["georef"] == "APROXIMADO" for s in admin.get("/api/estado").json["semaforos"])
    assert admin.post("/api/semaforos", json={"lat": -31.3, "lon": -54.1, "georef": "TALVEZ"}, headers=H).status_code == 400
    sid = admin.post("/api/semaforos", json={"lat": -31.33, "lon": -54.10, "georef": "REAL"}, headers=H).json["id"]
    fic = admin.post("/api/semaforos", json={"lat": -31.34, "lon": -54.10}, headers=H).json["id"]                # fictício (padrão)
    assert {s["id"]: s["georef"] for s in admin.get("/api/semaforos").json}[fic] == "FICTICIO"
    assert {s["id"]: s["georef"] for s in admin.get("/api/semaforos").json}[sid] == "REAL"
    L = lambda i, g: admin.post("/api/locais", json={"id": i, "nome": i, "lat": -31.33, "lon": -54.11, "georef": g}, headers=H)
    assert L("PA", "REAL").status_code == 201 and L("PB", "REAL").status_code == 201 and L("PC", "FICTICIO").status_code == 201
    mk = lambda rid, o, d: admin.post("/api/rotas", json={"id": rid, "nome": rid, "origem_id": o, "destino_id": d, "distancia_final_m": 100,
                                                        "paradas": [{"semaforo_id": sid, "via": "PRINCIPAL", "distancia_anterior_m": 200}]}, headers=H).json
    assert mk("RR", "PA", "PB")["georef"] == "REAL"                            # tudo real
    assert mk("RF", "PA", "PC")["georef"] == "FICTICIO"                        # basta UM ponto fictício
    mista = admin.post("/api/rotas", json={"id": "RM", "nome": "RM", "origem_id": "PA", "destino_id": "PB", "distancia_final_m": 100,
                       "paradas": [{"semaforo_id": sid, "via": "PRINCIPAL", "distancia_anterior_m": 200},
                                   {"semaforo_id": fic, "via": "PRINCIPAL", "distancia_anterior_m": 200}]}, headers=H).json
    assert mista["georef"] == "FICTICIO"                                       # origem/destino/1 cruzamento reais, 1 cruzamento fictício
    assert admin.put(f"/api/semaforos/{sid}", json={"lat": -31.33, "lon": -54.10}, headers=H).json["georef"] == "REAL"   # edição não "rebaixa"


# ---- integridade do banco depois de uso real (ao vivo + experimento + exclusões)
def test_integridade_referencial_do_banco_apos_uso_completo(tmp_path):
    from ondaverde import experiments
    from ondaverde.app import create_app
    a = create_app(str(tmp_path / "i.db"), start_runner=False, secret="x")
    c = a.test_client()
    c.post("/api/auth/login", json={"tipo": "ADMIN", "usuario": "admin", "senha": "admin123"}, headers=H)
    w, db = a.extensions["ov"].world, a.extensions["ov"].db
    c.post("/api/atendimentos", json={"ambulancia": "AMB-01", "rota_id": "ROTA_A"}, headers=H)
    c.post("/api/atendimentos", json={"ambulancia": "AMB-02", "rota_id": "ROTA_C"}, headers=H)
    for _ in range(300):
        w.step(0.1)
    c.post("/api/atendimentos/1/encerrar", headers=H)                       # um interrompido, outro concluído
    while w.vehicles:
        w.step(0.1)
    experiments.start(db, "ROTA_B", 3, 1, 60, sync=True)
    c.delete("/api/ambulancias/AMB-01", headers=H)                          # com histórico: só inativa
    c.delete("/api/rotas/ROTA_C", headers=H)                                # com histórico: só inativa
    assert db.query("PRAGMA foreign_key_check") == []
    assert db.query_one("PRAGMA integrity_check")["integrity_check"] == "ok"
    orfas = db.query("SELECT p.id FROM passagens p LEFT JOIN atendimentos a ON a.id=p.atendimento_id WHERE a.id IS NULL")
    assert orfas == []
    assert db.query_one("SELECT COUNT(*) n FROM atendimentos WHERE status='EM_ANDAMENTO'")["n"] == 0


# ---- nenhum teste "escondido": toda função com assert em tests/ precisa começar com test_ (ou ser helper conhecido)
def test_nenhum_teste_fica_sem_ser_descoberto():
    import ast
    import glob
    helpers = {"sse", "run", "drive", "car", "login", "offsets_zero", "zeros", "run_all", "conflito", "passou", "types", "crew",
               "js_urls", "normalize", "conftest", "_make", "live_server", "hook", "ciclo", "ev", "g", "L", "mk", "act"}
    for f in glob.glob(os.path.join(os.path.dirname(__file__), "test_*.py")):
        tree = ast.parse(open(f, encoding="utf-8").read())
        for n in tree.body:
            if isinstance(n, ast.FunctionDef) and not n.name.startswith("test_") and n.name not in helpers:
                assert not any(isinstance(x, ast.Assert) for x in ast.walk(n)), (f, n.name)


import os  # noqa: E402  (usado acima)
