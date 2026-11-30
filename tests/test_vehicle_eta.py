"""Itens 5, 6, 7, 8 — ETA e comportamento da ambulância diante dos semáforos."""
import pytest

from conftest import types
from ondaverde.geo import RouteGeometry, eta_kinematic
from ondaverde.vehicle import Vehicle

ROUTE = {"id": "T", "nome": "T", "origem": {"id": "O", "nome": "O", "lat": 0, "lon": 0},
         "destino": {"id": "D", "nome": "D", "lat": 0, "lon": 0.01}, "distancia_final_m": 200,
         "paradas": [{"semaforo_id": "S1", "nome": "S1", "via": "PRINCIPAL", "distancia_anterior_m": 300, "lat": 0, "lon": 0.004}]}


def drive(light_fn, scenario="SEM_ONDA_VERDE", max_t=200):
    v = Vehicle("A", RouteGeometry(ROUTE), scenario)
    t, trace = 0.0, []
    while v.active and t < max_t:
        v.step(0.1, t, lambda sid, via: light_fn(t))
        t += 0.1
        trace.append((t, v.s, v.v))
    return v, trace


# ---------------------------------------------------------------- ETA
def test_eta_cinematico_valores_conhecidos():
    assert eta_kinematic(100, 10, 10, 2.5) == pytest.approx(10.0)              # velocidade constante
    assert eta_kinematic(0, 5, 10, 2.5) == 0
    # parado, acelerando 2,5 m/s² até 16,67 m/s: 55,6 m em 6,67 s; depois constante
    assert eta_kinematic(55.5, 0, 16.67, 2.5) == pytest.approx((2 * 55.5 / 2.5) ** 0.5, rel=.01)
    assert eta_kinematic(300, 0, 16.67, 2.5) == pytest.approx(6.67 + (300 - 55.6) / 16.67, rel=.01)


def test_eta_previsto_confere_com_tempo_real_sem_obstaculos():
    v = Vehicle("A", RouteGeometry(ROUTE), "SEM_ONDA_VERDE")
    prev = v.eta_to(300, 0.0)
    t = 0.0
    while v.s < 300:
        v.step(0.1, t, lambda *a: "VERDE"); t += 0.1
    assert t == pytest.approx(prev, abs=0.3)


def test_eta_recalcula_apos_mudanca_de_velocidade_e_parada_e_pausa():
    v = Vehicle("A", RouteGeometry(ROUTE), "SEM_ONDA_VERDE", cruise_kmh=60)
    for i in range(100):
        v.step(0.1, i * 0.1, lambda *a: "VERDE")
    e60 = v.eta_to(300, 10.0)
    v.set_speed_kmh(30)
    assert v.eta_to(300, 10.0) > e60 * 1.5                                      # mais devagar -> ETA maior
    v.set_speed_kmh(80)
    assert v.eta_to(300, 10.0) < e60                                            # mais rápido -> ETA menor
    v.simulate_stop(20, 10.0)
    assert v.eta_to(300, 10.0) > 20                                             # parada simulada soma ao ETA
    v.pause()
    assert v.eta_to(300, 10.0) is None                                          # pausada: sem previsão


def test_velocidade_invalida_e_rejeitada():
    v = Vehicle("A", RouteGeometry(ROUTE), "SEM_ONDA_VERDE")
    for bad in (5, 200, -1):
        with pytest.raises(ValueError):
            v.set_speed_kmh(bad)


# ---------------------------------------------------- obediência ao semáforo
def test_ambulancia_para_no_vermelho_e_retoma_no_verde():
    v, trace = drive(lambda t: "VERMELHO" if t < 30 else "VERDE")
    line = 300 - 8
    parado = [(t, s) for t, s, vel in trace if vel < 0.05 and 15 < t < 29.9]
    assert parado and all(s <= line + 1e-6 for _, s in parado)                 # parou ANTES da faixa
    assert max(s for t, s, _ in trace if t < 30) <= line + 1e-6                 # nunca cruzou enquanto vermelho
    p = v.passagens[0]
    assert p["luz"] == "VERDE" and p["parou"] and not p["onda_cumprida"] and p["t"] > 30
    assert v.stats["paradas"] == 1 and v.stats["parado_semaforo_s"] > 5
    assert v.status == "CONCLUIDO"


def test_ambulancia_passa_direto_quando_verde_e_conta_onda_cumprida():
    v, _ = drive(lambda t: "VERDE")
    p = v.passagens[0]
    assert p["onda_cumprida"] and not p["parou"] and v.stats["paradas"] == 0


def test_amarelo_para_se_da_tempo_e_atravessa_se_nao_da():
    # amarelo longe da faixa: para
    v, trace = drive(lambda t: "VERDE" if t < 5 else ("AMARELO" if t < 8 else "VERMELHO") if t < 40 else "VERDE")
    assert v.stats["paradas"] == 1 and v.stats["vermelho_forcado"] == 0
    # amarelo quando já é impossível frear com conforto: atravessa (zona de dilema)
    v2 = Vehicle("A", RouteGeometry(ROUTE), "SEM_ONDA_VERDE", cruise_kmh=60)
    v2.s, v2.v = 292 - 20, 16.6                                               # 20 m da faixa a 60 km/h
    for i in range(80):
        v2.step(0.1, i * 0.1, lambda *a: "AMARELO" if i < 20 else "VERMELHO")
    assert v2.passagens and v2.passagens[0]["luz"] in ("AMARELO", "VERMELHO")


def test_pausa_e_parada_simulada_param_o_veiculo():
    v = Vehicle("A", RouteGeometry(ROUTE), "SEM_ONDA_VERDE")
    for i in range(60):
        v.step(0.1, i * 0.1, lambda *a: "VERDE")
    v.pause()
    for i in range(80):
        v.step(0.1, 6 + i * 0.1, lambda *a: "VERDE")
    s = v.s
    assert v.v == 0 and v.status == "PAUSADO"
    v.step(0.1, 14, lambda *a: "VERDE")
    assert v.s == s
    v.resume()
    for i in range(30):
        v.step(0.1, 14 + i * 0.1, lambda *a: "VERDE")
    assert v.s > s and v.status == "EM_ANDAMENTO"
    v.simulate_stop(5, 17.0)
    for i in range(30):
        v.step(0.1, 17.0 + i * 0.1, lambda *a: "VERDE")
    assert v.v < 0.5


# -------------------------------------- integração com o mundo (backend real)
def offsets_zero(db, **kw):
    off = {s["id"]: 0.0 for s in db.list_semaforos()}
    off.update(kw)
    return off


def test_no_mundo_real_ambulancia_obedece_o_semaforo_do_motor(db, make_world):
    """S1 começa com a via transversal verde: a rota chega pela principal e precisa esperar o motor abrir."""
    w = make_world(offsets_zero(db, S1=25.0))                                    # S1: P_YELLOW em t=0, P_GREEN só em t=28
    w.start_atendimento("AMB-01", "ROTA_A", "SEM_ONDA_VERDE")
    passou_em = None
    while w.vehicles and w.t < 400:
        w.step(0.1)
        v = w.vehicles.get("AMB-01")
        if v and v.passagens and passou_em is None:
            passou_em = w.t
            assert w.engine.light_for("S1", "PRINCIPAL") == "VERDE"              # só atravessou com VERDE do motor
    p = [e for e in types(w, "PASSAGEM") if e["semaforo_id"] == "S1"][0]
    assert "após esperar" in p["descricao"] or "sem parar" in p["descricao"]
    assert passou_em >= 28.0 - 1                                                 # não passou antes de abrir
