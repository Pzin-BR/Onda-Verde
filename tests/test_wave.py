"""Itens 4, 9, 10 — onda verde adaptativa, retorno ao normal e duas ambulâncias."""
import pytest

from ondaverde import config as C
from conftest import types
from ondaverde.phase_engine import LIGHTS


def zeros(db, **kw):
    off = {s["id"]: 0.0 for s in db.list_semaforos()}
    off.update(kw)
    return off


def run_all(w, limit=600):
    while w.vehicles and w.t < limit:
        w.step(0.1)
        for sid, x in w.engine.x.items():
            lp, lt = LIGHTS[x.phase]
            assert not (lp == "VERDE" and lt == "VERDE")                         # segurança em TODO passo


def test_onda_verde_passa_sem_parar_onde_ciclo_normal_pararia(db, make_world):
    off = zeros(db, S1=25, S2=40, S3=10, S4=30, S5=20, S6=45)                    # fases propositalmente ruins
    w0 = make_world(off); a0 = w0.start_atendimento("AMB-01", "ROTA_A", "SEM_ONDA_VERDE"); run_all(w0)
    w1 = make_world(off); a1 = w1.start_atendimento("AMB-01", "ROTA_A", "COM_ONDA_VERDE"); run_all(w1)
    A, B = db.get_atendimento(a0), db.get_atendimento(a1)
    assert A["status"] == B["status"] == "CONCLUIDO"
    assert A["numero_paradas"] >= 1 and B["numero_paradas"] == 0
    assert B["duracao_s"] < A["duracao_s"]
    assert B["ondas_cumpridas"] == B["passagens_total"] == len(db.get_rota("ROTA_A")["paradas"])
    assert B["duracao_s"] == pytest.approx(db.get_rota("ROTA_A")["distancia_total_m"] / (60 / 3.6) + 3.5, abs=6)


def test_eventos_da_onda_verde_na_ordem_esperada(db, make_world):
    w = make_world(zeros(db, S1=25, S2=40)); w.start_atendimento("AMB-01", "ROTA_B", "COM_ONDA_VERDE"); run_all(w)
    tipos = [e["tipo"] for e in w.rec.memory]
    for t in ("ATENDIMENTO_INICIADO", "DESLOCAMENTO_INICIADO", "PRIORIDADE_CONCEDIDA", "SEMAFORO_VERDE", "SEMAFORO_AMARELO",
              "SEMAFORO_VERMELHO", "PASSAGEM", "PRIORIDADE_ENCERRADA", "ATENDIMENTO_CONCLUIDO", "SISTEMA_NORMAL", "ETA_RECALCULADO"):
        assert t in tipos, t
    assert tipos.index("ATENDIMENTO_INICIADO") < tipos.index("PRIORIDADE_CONCEDIDA") < tipos.index("PASSAGEM") < tipos.index("ATENDIMENTO_CONCLUIDO")
    assert tipos[-1] == "SISTEMA_NORMAL"
    # a prioridade de cada cruzamento é encerrada DEPOIS da passagem por ele
    for stop in db.get_rota("ROTA_B")["paradas"]:
        sid = stop["semaforo_id"]
        ip = next(i for i, e in enumerate(w.rec.memory) if e["tipo"] == "PASSAGEM" and e["semaforo_id"] == sid)
        ie = next(i for i, e in enumerate(w.rec.memory) if e["tipo"] == "PRIORIDADE_ENCERRADA" and e["semaforo_id"] == sid)
        assert ie > ip


def test_ao_terminar_todos_os_semaforos_voltam_ao_ciclo_normal(db, make_world):
    w = make_world(); w.start_atendimento("AMB-01", "ROTA_A"); run_all(w)
    assert all(x.priority is None for x in w.engine.x.values()) and not w.priority_owner
    assert w.mode == "NORMAL"
    # e continuam ciclando normalmente depois
    antes = {sid: x.phase for sid, x in w.engine.x.items()}
    for _ in range(600):
        w.step(0.1)
    assert any(w.engine.x[s].phase != antes[s] for s in antes)
    for e in [e for e in w.rec.memory if e["tipo"].startswith("SEMAFORO_") and e["t_sim"] > w.t - 50]:
        assert "ciclo normal" in e["descricao"]


def test_recalcula_ao_mudar_velocidade_e_registra_eventos(db, make_world):
    w = make_world(zeros(db)); w.start_atendimento("AMB-01", "ROTA_A")
    v = w.vehicles["AMB-01"]
    idx = next(i for i, stop in enumerate(v.geo.stops) if stop["id"] == "S3")
    v.next_idx = idx; v.s = v.geo.stops[idx]["s"] - 250; v.v = 60 / 3.6
    w.planner.update(w.t)
    eta60 = w.planner.eta_cache[("AMB-01", "S3")]
    w.set_speed("AMB-01", 30)
    w.step(0.1)
    assert w.planner.eta_cache[("AMB-01", "S3")] > eta60 + 10
    assert types(w, "VELOCIDADE_ALTERADA") and any("recalculado" in e["descricao"] for e in types(w, "ETA_RECALCULADO"))
    w.pause("AMB-01"); w.step(0.1)
    assert ("AMB-01", "S3") in w.planner.eta_cache                                # mantém último valor, mas sem janela nova


def test_pausada_nao_reserva_janela_e_retoma_com_novas_previsoes(db, make_world):
    w = make_world(zeros(db)); w.start_atendimento("AMB-01", "ROTA_A")
    for _ in range(50):
        w.step(0.1)
    w.pause("AMB-01")
    for _ in range(20):
        w.step(0.1)
    assert all(x.priority is None for x in w.engine.x.values())                   # sem previsão => volta ao normal
    w.resume("AMB-01")
    for _ in range(5):
        w.step(0.1)
    assert any(x.priority for x in w.engine.x.values())


def test_janela_perdida_registrada_e_verde_nao_forcado(db, make_world):
    w = make_world(zeros(db, S1=0)); w.start_atendimento("AMB-01", "ROTA_A", "COM_ONDA_VERDE")
    # bloqueia o 1º cruzamento: a via transversal acabou de abrir (verde mínimo ainda não cumprido) e a ambulância já está colada nele
    v = w.vehicles["AMB-01"]; stop = v.geo.stops[0]
    x = w.engine.x[stop["id"]]; x.phase, x.phase_start = "T_GREEN", w.t
    v.s = stop["s"] - C.STOP_LINE_M - 4; v.v = 16.0; v.next_idx = 0
    for _ in range(40):
        w.step(0.1)
        assert not (x.phase == "P_GREEN" and w.t - x.phase_start < 0)            # nada forçado
    assert types(w, "JANELA_PERDIDA")
    run_all(w)
    a = db.get_atendimento(v.atendimento_id)
    assert a["janelas_perdidas"] >= 1 and a["status"] == "CONCLUIDO"


# ----------------------------------------------------------- duas ambulâncias
def conflito(db):
    """Duas rotas curtas que chegam ao S4 AO MESMO TEMPO, uma pela principal e outra pela transversal."""
    db.save_rota("RX", "X", "BASE", "HOSP1", 300, [{"semaforo_id": "S4", "via": "PRINCIPAL", "distancia_anterior_m": 300}])
    db.save_rota("RY", "Y", "OCOR1", "HOSP2", 300, [{"semaforo_id": "S4", "via": "TRANSVERSAL", "distancia_anterior_m": 300}])


def passou(w, amb):
    return next(e for e in w.rec.memory if e["tipo"] == "PASSAGEM" and e["ambulancia"] == amb)


def test_duas_ambulancias_politica_por_nivel_de_emergencia(db, make_world):
    conflito(db)
    w = make_world(zeros(db, S4=0)); w.reload_network()
    w.start_atendimento("AMB-01", "RX", nivel="MEDIA")
    w.start_atendimento("AMB-02", "RY", nivel="CRITICA")                          # chegou depois, porém mais grave
    run_all(w)
    rec = types(w, "PRIORIDADE_RECUSADA"); conc = types(w, "PRIORIDADE_CONCEDIDA")
    assert any(e["ambulancia"] == "AMB-01" for e in rec)                          # a MEDIA foi recusada
    assert any(e["ambulancia"] == "AMB-02" and e["semaforo_id"] == "S4" for e in conc)
    a1, a2 = [db.get_atendimento(i) for i in (1, 2)]
    assert a2["numero_paradas"] == 0 and a2["ondas_cumpridas"] == 1               # a crítica passou direto
    assert a1["status"] == a2["status"] == "CONCLUIDO"                            # a outra não ficou presa: passou depois
    assert passou(w, "AMB-02")["t_sim"] <= passou(w, "AMB-01")["t_sim"]


def test_duas_ambulancias_mesmo_nivel_vence_menor_eta(db, make_world):
    conflito(db)
    w = make_world(zeros(db, S4=0)); w.reload_network()
    w.start_atendimento("AMB-01", "RX", nivel="ALTA", speed_kmh=40)               # mais lenta -> ETA maior
    w.start_atendimento("AMB-02", "RY", nivel="ALTA", speed_kmh=70)
    w.step(0.1)
    assert w.priority_owner["S4"] == "AMB-02"
    assert any(e["ambulancia"] == "AMB-01" for e in types(w, "PRIORIDADE_RECUSADA"))


def test_duas_ambulancias_empate_total_vence_quem_pediu_primeiro(db, make_world):
    conflito(db)
    w = make_world(zeros(db, S4=0)); w.reload_network()
    w.start_atendimento("AMB-01", "RX", nivel="ALTA", speed_kmh=60)
    w.step(0.1)                                                                   # AMB-01 pediu primeiro
    w.start_atendimento("AMB-02", "RY", nivel="ALTA", speed_kmh=60)
    w.step(0.1)
    # ETAs praticamente iguais; o desempate final é a ordem de solicitação
    assert w.priority_owner["S4"] == "AMB-01"


def test_duas_ambulancias_na_mesma_via_compartilham_o_verde(db, make_world):
    w = make_world(zeros(db)); w.start_atendimento("AMB-01", "ROTA_A"); w.start_atendimento("AMB-03", "ROTA_A")
    run_all(w)
    assert not types(w, "PRIORIDADE_RECUSADA")                                    # mesma via: sem conflito
    assert db.get_atendimento(1)["numero_paradas"] == db.get_atendimento(2)["numero_paradas"] == 0


def test_duas_rotas_do_seed_em_conflito_real_terminam_e_nunca_dois_verdes(db, make_world):
    for off in (0, 15, 30, 45):
        w = make_world(zeros(db, S4=off, S5=off + 7))
        w.start_atendimento("AMB-01", "ROTA_A", nivel="ALTA")
        w.start_atendimento("AMB-02", "ROTA_C", nivel="CRITICA")
        run_all(w)
        assert not w.vehicles


def test_mesma_ambulancia_nao_pode_ter_dois_atendimentos(db, make_world):
    from ondaverde.world import WorldError
    w = make_world(); w.start_atendimento("AMB-01", "ROTA_A")
    with pytest.raises(WorldError):
        w.start_atendimento("AMB-01", "ROTA_B")
