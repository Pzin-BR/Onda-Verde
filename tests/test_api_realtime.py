"""Itens 13 e 14 — atualização em tempo real da central e do painel da ambulância; permissões e validações da API."""
import json

import pytest

from conftest import H, crew


def sse(resp, n=3, want=("estado",)):
    """Lê n quadros do fluxo SSE e devolve [(evento, dados)]."""
    out, buf = [], ""
    for chunk in resp.response:
        buf += chunk.decode() if isinstance(chunk, bytes) else chunk
        while "\n\n" in buf:
            frame, buf = buf.split("\n\n", 1)
            ev, data = None, None
            for ln in frame.splitlines():
                if ln.startswith("event:"):
                    ev = ln[6:].strip()
                elif ln.startswith("data:"):
                    data = json.loads(ln[5:].strip())
            if ev:
                out.append((ev, data))
        if sum(1 for e, _ in out if e in want) >= n:
            break
    resp.close()
    return out


def test_requisicoes_sem_login_sao_negadas(app):
    c = app.test_client()
    for u in ("/api/estado", "/api/stream", "/api/eventos", "/api/rotas", "/api/ambulancias"):
        assert c.get(u).status_code == 401
    assert c.get("/").status_code == 302


def test_csrf_exige_cabecalho(app):
    c = app.test_client()
    assert c.post("/api/auth/login", json={"tipo": "ADMIN", "usuario": "admin", "senha": "admin123"}).status_code == 400


def test_login_invalido_e_limite_de_tentativas(app):
    c = app.test_client()
    for _ in range(8):
        assert c.post("/api/auth/login", json={"tipo": "ADMIN", "usuario": "admin", "senha": "x"}, headers=H).status_code == 401
    assert c.post("/api/auth/login", json={"tipo": "ADMIN", "usuario": "admin", "senha": "admin123"}, headers=H).status_code == 429
    from ondaverde import api
    api._fails.clear()


def test_central_recebe_atualizacoes_em_tempo_real(app, admin, ctx, deterministic_road_data):
    deterministic_road_data(app)
    r1 = admin.get("/api/stream", buffered=False)
    ctx.world.step(0.1)
    ini = [d for e, d in sse(r1, 1) if e == "estado"][0]
    assert ini["modo"] == "NORMAL" and ini["contagens"]["em_atendimento"] == 0 and len(ini["semaforos"]) == 10
    assert admin.post("/api/atendimentos", json={"ambulancia": "AMB-01", "local_chamado_id": "OCOR1"}, headers=H).status_code == 201
    for _ in range(100):
        ctx.world.step(0.1)
    r2 = admin.get("/api/stream", buffered=False)
    quadros = sse(r2, 1, want=("estado",))
    s = [d for e, d in quadros if e == "estado"][0]
    assert s["modo"] == "EMERGENCIA" and s["contagens"]["em_atendimento"] == 1 and s["contagens"]["semaforos_prioridade"] >= 1
    a = s["ambulancias"][0]
    assert a["codigo"] == "AMB-01" and a["v_kmh"] > 30 and a["pos_m"] > 50
    evs = [d for e, d in quadros if e == "evento"]
    assert any(e["tipo"] == "ATENDIMENTO_INICIADO" for e in evs)                      # eventos chegam sem recarregar
    prev = a["pos_m"]
    for _ in range(50):
        ctx.world.step(0.1)
    assert admin.get("/api/estado").json["ambulancias"][0]["pos_m"] > prev             # estado muda sozinho conforme a simulação


@pytest.mark.parametrize(("codigo", "pin"), (("AMB-01", "1111"), ("AMB-02", "2222"), ("AMB-03", "3333")))
def test_chamados_de_todas_ambulancias_partem_da_base_e_hospital_do_local_do_chamado(
        app, admin, ctx, deterministic_road_data, codigo, pin):
    deterministic_road_data(app)
    chamada = admin.post("/api/chamados", json={"ambulancia": codigo, "local_id": "OCOR1"}, headers=H)
    equipe = crew(app, codigo, pin)
    aceito = equipe.post(f"/api/chamados/{chamada.json['id']}/aceitar", headers=H)
    assert aceito.status_code == 200

    vehicle = ctx.world.vehicles[codigo]
    base = ctx.db.get_local("BASE")
    assert vehicle.geo.route["origem"]["id"] == "BASE"
    assert vehicle.geo.position_at(0)[:2] == (base["lat"], base["lon"])

    vehicle.s = vehicle.geo.length
    vehicle.awaiting_hospital = True
    vehicle.status = "AGUARDANDO_DESTINO"
    route = ctx.world.choose_hospital(codigo, "HOSP1")
    chamada_ponto = next(p for p in route["trajeto"] if p["kind"] == "chamado")
    local_chamado = ctx.db.get_local("OCOR1")
    assert chamada_ponto["id"] == "OCOR1"
    assert (chamada_ponto["lat"], chamada_ponto["lon"]) == (local_chamado["lat"], local_chamado["lon"])
    assert route["trajeto"][0]["id"] == "BASE"
    assert route["destino"]["id"] == "HOSP1"


def test_evento_novo_e_entregue_ao_assinante_ao_vivo(app, admin, ctx):
    q = ctx.bus.subscribe()
    ctx.world.emit("PASSAGEM", "teste", "INFO", sid="S1", amb="AMB-01")
    ev = q.get(timeout=1)
    assert ev["tipo"] == "PASSAGEM" and ev["semaforo_id"] == "S1" and ev["id"]


def test_painel_da_ambulancia_recebe_somente_a_propria_ambulancia(app, admin, ctx):
    ctx.world.start_atendimento("AMB-01", "ROTA_A")
    ctx.world.start_atendimento("AMB-02", "ROTA_C")
    for _ in range(80):
        ctx.world.step(0.1)
    eq = crew(app, "AMB-02", "2222")
    quadros = sse(eq.get("/api/stream", buffered=False), 1)
    s = [d for e, d in quadros if e == "estado"][0]
    assert [a["codigo"] for a in s["ambulancias"]] == ["AMB-02"]
    a = s["ambulancias"][0]
    assert a["proximo"]["sid"] == "S8" and a["proximo"]["dist_m"] > 0 and a["proximo"]["eta_s"] is not None
    assert len(a["semaforos"]) == 3 and a["onda_verde_ativa"] and a["trecho_percorrido"] and a["trecho_restante"]
    for k in ("dist_percorrida_m", "dist_restante_m", "tempo_decorrido_s", "eta_destino_s", "origem", "destino", "rota_nome", "v_kmh"):
        assert k in a
    assert all(e.get("ambulancia") in (None, "AMB-02") for e in [d for e, d in quadros if e == "evento"])


def test_equipe_nao_controla_outra_ambulancia_nem_o_sistema(app, admin, ctx, deterministic_road_data):
    deterministic_road_data(app)
    aid = ctx.world.start_atendimento("AMB-01", "ROTA_A")
    e2 = crew(app, "AMB-02", "2222")
    assert e2.post(f"/api/atendimentos/{aid}/encerrar", headers=H).status_code == 403
    assert e2.post("/api/atendimentos", json={"ambulancia": "AMB-01", "rota_id": "ROTA_A"}, headers=H).status_code == 403
    for method, url, body in (("post", "/api/ambulancias", {"codigo": "ZZ", "nome": "z", "pin": "1234"}),
                              ("put", "/api/semaforos/S1", {"lat": 0, "lon": 0}), ("delete", "/api/rotas/ROTA_A", None),
                              ("post", "/api/simulacao/fator", {"fator": 2}), ("post", "/api/experimentos", {"rota_id": "ROTA_A"})):
        assert getattr(e2, method)(url, json=body, headers=H).status_code == 403
    assert e2.get("/api/metricas/painel").status_code == 403
    assert e2.get(f"/api/atendimentos/{aid}").status_code == 403
    assert e2.get("/api/ambulancias").json[0]["codigo"] == "AMB-02" and len(e2.get("/api/ambulancias").json) == 1
    # A equipe não inicia rotas arbitrárias; aceita uma chamada e usa o cenário autorizado pela central.
    assert e2.post("/api/atendimentos", json={"ambulancia": "AMB-02", "local_chamado_id": "OCOR1"}, headers=H).status_code == 403
    call = admin.post("/api/chamados", json={"ambulancia": "AMB-02", "local_id": "OCOR1"}, headers=H)
    assert call.status_code == 201
    r = e2.post(f"/api/chamados/{call.json['id']}/aceitar", headers=H)
    assert r.status_code == 200 and ctx.world.vehicles["AMB-02"].scenario == "COM_ONDA_VERDE"
    assert e2.post(f"/api/atendimentos/{r.json['id']}/pausar", headers=H).status_code == 200


def test_pin_errado_e_equipe_inexistente(app):
    c = app.test_client()
    assert c.post("/api/auth/login", json={"tipo": "EQUIPE", "codigo": "AMB-01", "pin": "0000"}, headers=H).status_code == 401
    assert c.post("/api/auth/login", json={"tipo": "EQUIPE", "codigo": "NAO-EXISTE", "pin": "1111"}, headers=H).status_code == 401


# ---------------------------------------------------- CRUD e validações
def test_crud_ambulancia_com_validacao(admin, ctx):
    ok = admin.post("/api/ambulancias", json={"codigo": "amb-10", "nome": "Nova", "placa": "ABC1D23", "tipo": "USB", "pin": "4321"}, headers=H)
    assert ok.status_code == 201 and ok.json["codigo"] == "AMB-10"
    assert admin.post("/api/ambulancias", json={"codigo": "AMB-10", "nome": "x", "pin": "4321"}, headers=H).status_code == 409
    for bad in ({"codigo": "A", "nome": "x", "pin": "1234"}, {"codigo": "A B", "nome": "x", "pin": "1234"},
                {"codigo": "AMB-11", "nome": "x", "pin": "12"}, {"codigo": "AMB-11", "nome": "x", "pin": "abcd"},
                {"codigo": "AMB-11", "nome": "", "pin": "1234"}, {"codigo": "AMB-11", "nome": "x", "pin": "1234", "tipo": "FOGUETE"}):
        assert admin.post("/api/ambulancias", json=bad, headers=H).status_code == 400, bad
    assert admin.put("/api/ambulancias/AMB-10", json={"nome": "Editada", "pin": "9999"}, headers=H).json["nome"] == "Editada"
    assert ctx.db.check_pin("AMB-10", "9999")
    assert all("pin_hash" not in a for a in admin.get("/api/ambulancias").json)
    assert admin.delete("/api/ambulancias/AMB-10", headers=H).json["resultado"] == "removida"
    assert admin.delete("/api/ambulancias/AMB-10", headers=H).status_code == 404


def test_excluir_ambulancia_com_historico_apenas_inativa_e_em_atendimento_e_bloqueado(admin, ctx):
    ctx.world.start_atendimento("AMB-03", "ROTA_C")
    assert admin.delete("/api/ambulancias/AMB-03", headers=H).status_code == 409
    while ctx.world.vehicles:
        ctx.world.step(0.1)
    assert admin.delete("/api/ambulancias/AMB-03", headers=H).json["resultado"] == "inativada"
    assert ctx.db.get_atendimento(1)["ambulancia"] == "AMB-03"                       # histórico preservado


def test_crud_semaforo_rota_local_e_integridade(admin, ctx):
    r = admin.post("/api/semaforos", json={"lat": -31.34, "lon": -54.11, "via_principal": "Av. X", "via_transversal": "Rua Y", "amarelo_s": 4}, headers=H)
    assert r.status_code == 201 and r.json["id"] == "S11" and ctx.world.engine.x.get("S11")
    assert admin.post("/api/semaforos", json={"lat": 0, "lon": 0, "amarelo_s": 1}, headers=H).status_code == 400          # amarelo curto
    assert admin.post("/api/semaforos", json={"lat": 999, "lon": 0}, headers=H).status_code == 400
    assert admin.put("/api/semaforos/S11", json={"lat": -31.34, "lon": -54.11, "verde_principal_s": 30}, headers=H).status_code == 200
    assert admin.delete("/api/semaforos/S1", headers=H).status_code == 409                                                   # está em rotas
    rota = {"id": "R_T", "nome": "Teste", "origem_id": "BASE", "destino_id": "HOSP1", "distancia_final_m": 100,
            "paradas": [{"semaforo_id": "S11", "via": "PRINCIPAL", "distancia_anterior_m": 200}, {"semaforo_id": "S2", "via": "TRANSVERSAL", "distancia_anterior_m": 150}]}
    assert admin.post("/api/rotas", json=rota, headers=H).status_code == 201 and "R_T" in ctx.world.routes
    for mut in ({"origem_id": "HOSP1"}, {"paradas": []}, {"destino_id": "XXX"}, {"id": "R_T"}):
        assert admin.post("/api/rotas", json={**rota, "id": "R_Z", **mut}, headers=H).status_code in (400, 404, 409), mut
    bad = {**rota, "id": "R_Q", "paradas": [{"semaforo_id": "S2", "via": "DIAGONAL", "distancia_anterior_m": 100}]}
    assert admin.post("/api/rotas", json=bad, headers=H).status_code == 400
    bad["paradas"] = [{"semaforo_id": "S2", "via": "PRINCIPAL", "distancia_anterior_m": -5}]
    assert admin.post("/api/rotas", json=bad, headers=H).status_code == 400
    achou = admin.get("/api/rotas/buscar?origem=BASE&destino=HOSP1").json
    assert [x["id"] for x in achou][0] == "R_T" or "ROTA_A" in [x["id"] for x in achou]
    assert admin.delete("/api/semaforos/S11", headers=H).status_code == 409
    assert admin.delete("/api/rotas/R_T", headers=H).json["resultado"] == "removida"
    assert admin.delete("/api/semaforos/S11", headers=H).status_code == 200
    assert admin.post("/api/locais", json={"id": "L9", "nome": "Praça", "lat": -31.3, "lon": -54.1}, headers=H).status_code == 201
    assert admin.delete("/api/locais/BASE", headers=H).status_code == 409                                                    # origem de rota
    assert admin.delete("/api/locais/L9", headers=H).status_code == 200


def test_editar_rota_em_atendimento_e_bloqueado_e_entradas_invalidas_no_atendimento(admin, ctx):
    assert admin.post("/api/atendimentos", json={"ambulancia": "AMB-01", "local_chamado_id": "NAO_EXISTE"}, headers=H).status_code == 404
    assert admin.post("/api/atendimentos", json={"ambulancia": "NAO", "local_chamado_id": "OCOR1"}, headers=H).status_code == 404
    assert admin.post("/api/atendimentos", json={"ambulancia": "AMB-01", "local_chamado_id": "OCOR1", "nivel": "XX"}, headers=H).status_code == 400
    assert admin.post("/api/atendimentos", json={"ambulancia": "AMB-01", "local_chamado_id": "OCOR1", "velocidade_kmh": 500}, headers=H).status_code == 400
    assert admin.post("/api/atendimentos", json={"ambulancia": "AMB-01", "local_chamado_id": "OCOR1", "cenario": "OUTRO"}, headers=H).status_code == 400
    assert admin.post("/api/atendimentos", json={"ambulancia": "AMB-01", "local_chamado_id": "BASE"}, headers=H).status_code == 400
    assert admin.post("/api/atendimentos", data="lixo", headers=H).status_code == 400
    aid = ctx.world.start_atendimento("AMB-01", "ROTA_A")
    rota = admin.get("/api/rotas").json[0]
    assert admin.put("/api/rotas/ROTA_A", json={**rota, "paradas": rota["paradas"]}, headers=H).status_code == 409
    assert admin.post(f"/api/atendimentos/{aid}/velocidade", json={"velocidade_kmh": 50}, headers=H).status_code == 404
    assert admin.post(f"/api/atendimentos/{aid}/parada", json={"duracao_s": 9999}, headers=H).status_code == 400
    assert admin.post(f"/api/atendimentos/{aid}/retomar", headers=H).status_code == 409                                     # não estava pausado
    assert admin.post(f"/api/atendimentos/{aid}/voar", headers=H).status_code == 404
    assert admin.post("/api/atendimentos/999/pausar", headers=H).status_code == 404
    assert admin.post("/api/simulacao/fator", json={"fator": 3}, headers=H).status_code == 400
    assert admin.post("/api/simulacao/fator", json={"fator": 5}, headers=H).status_code == 200


def test_filtros_de_eventos(admin, ctx):
    ctx.world.start_atendimento("AMB-01", "ROTA_B")
    for _ in range(300):
        ctx.world.step(0.1)
    g = lambda q: admin.get("/api/eventos?" + q).json["eventos"]
    assert g("tipo=PRIORIDADE_CONCEDIDA") and all(e["tipo"] == "PRIORIDADE_CONCEDIDA" for e in g("tipo=PRIORIDADE_CONCEDIDA"))
    assert all(e["semaforo_id"] == "S7" for e in g("semaforo=S7")) and g("semaforo=S7")
    assert all(e["ambulancia"] == "AMB-01" for e in g("ambulancia=AMB-01")) and g("ambulancia=AMB-02") == []
    assert all(e["severidade"] == "SUCESSO" for e in g("severidade=SUCESSO"))
    assert g("de=2999-01-01") == [] and g("ate=2000-01-01") == []
    assert len(g("de=2000-01-01&ate=2999-12-31&limite=5")) == 5
    ids = [e["id"] for e in g("limite=10")]
    assert g(f"depois_de={ids[0]}") == []
