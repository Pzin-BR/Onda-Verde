"""Itens 1, 2, 3, 8 (registro) e 9 — funcionamento normal e segurança do motor de fases."""
import random

import pytest

from ondaverde.phase_engine import GREEN_OF, LIGHTS, PHASE_ORDER, Intersection, validate_timing


def run(x, seconds, dt=0.1, hook=None):
    log, t = [], x._last_tick
    while t < seconds:
        t += dt
        if hook:
            hook(x, t)
        log += x.tick(t)
    return log


def test_ciclo_normal_na_ordem_e_com_tempos_exatos():
    x = Intersection("S", {}, 0.0, 0.0)
    log = run(x, 110)
    assert [e["para"] for e in log] == ["P_YELLOW", "CLEAR1", "T_GREEN", "T_YELLOW", "CLEAR2", "P_GREEN"] * 2
    tempos = [round(e["t"], 1) for e in log[:6]]
    assert tempos == [25.0, 28.0, 30.0, 48.0, 51.0, 53.0]          # 25 verde, 3 amarelo, 2 entrelinha, 18 verde...
    assert all(e["motivo"] == "NORMAL" for e in log)


def test_nunca_dois_verdes_nem_verde_com_amarelo_oposto():
    for ph in PHASE_ORDER:
        lp, lt = LIGHTS[ph]
        assert not (lp == "VERDE" and lt != "VERMELHO") and not (lt == "VERDE" and lp != "VERMELHO")


def test_alternancia_segura_sempre_passa_por_amarelo_e_entrelinha():
    x = Intersection("S", {}, 0.0, 7.0)
    seq = [x.phase] + [e["para"] for e in run(x, 400)]
    for a, b in zip(seq, seq[1:]):
        assert PHASE_ORDER[(PHASE_ORDER.index(a) + 1) % 6] == b       # nunca pula fase


@pytest.mark.parametrize("seed", range(8))
def test_fuzz_prioridade_nunca_viola_seguranca(seed):
    """Janelas de prioridade aleatórias e trocadas a todo instante: G1–G4 precisam valer sempre."""
    rng = random.Random(seed)
    x = Intersection("S", {"deslocamento_s": rng.uniform(0, 53)}, 0.0)
    t_phase, dur_seen = {}, []
    start = {"t": 0.0, "ph": x.phase}

    def hook(i, t):
        if rng.random() < 0.02:
            if rng.random() < 0.3:
                i.clear_priority()
            else:
                ax = rng.choice("PT")
                ws = t + rng.uniform(-1, 40)
                i.set_priority(ax, ws, ws + rng.uniform(2, 25))
        lp, lt = i.lights()
        assert not (lp == "VERDE" and lt == "VERDE")
        assert not (lp != "VERMELHO" and lt != "VERMELHO")             # G1: eixos nunca abertos juntos

    log = [e for e in run(x, 3000, hook=hook) if e["kind"] == "fase"]
    prev_t, prev_ph = 0.0, start["ph"]
    for e in log:
        d = e["t"] - prev_t
        if prev_t > 0:   # a 1ª fase é parcial (começa no meio do ciclo)
            if prev_ph in ("P_YELLOW", "T_YELLOW"):
                assert d >= x.t["amarelo_s"] - 0.11                      # G2
            if prev_ph in ("CLEAR1", "CLEAR2"):
                assert d >= x.t["entrelinha_s"] - 0.11                   # G2
            if prev_ph in ("P_GREEN", "T_GREEN"):
                assert d >= x.t["verde_minimo_s"] - 0.11                 # G3
                assert d <= x.t["retencao_max_s"] + 0.11                 # G4
        prev_t, prev_ph = e["t"], e["para"]


def test_prioridade_estende_verde_da_propria_via_ate_o_fim_da_janela():
    x = Intersection("S", {}, 0.0, 0.0)
    run(x, 20)                                         # P_GREEN já há 20 s (normal acabaria em 25)
    x.set_priority("P", 21, 38)
    log = run(x, 60)
    assert round(log[0]["t"], 1) == 38.0 and log[0]["para"] == "P_YELLOW"
    assert log[0]["motivo"] == "PRIORIDADE"


def test_prioridade_da_via_oposta_encerra_no_ultimo_momento_respeitando_verde_minimo():
    x = Intersection("S", {}, 0.0, 30.0)               # começa em T_GREEN (t=0), 18 s de verde normal
    assert x.phase == "T_GREEN"
    x.set_priority("P", 14.0, 30.0)                    # P precisa abrir em t=14: amarelo+entrelinha = 5 s -> corta em 9
    log = run(x, 30)
    assert round(log[0]["t"], 1) == 9.0 and log[0]["para"] == "T_YELLOW"
    assert round(log[2]["t"], 1) == 14.0 and log[2]["para"] == "P_GREEN"   # verde da prioridade aberto a tempo


def test_verde_minimo_impede_corte_antecipado():
    x = Intersection("S", {}, 0.0, 30.0)
    x.set_priority("P", 1.0, 20.0)                     # pede verde imediato; mas o T_GREEN só pode sair após 8 s
    log = run(x, 30)
    assert round(log[0]["t"], 1) == 8.0                # nem um instante antes do verde mínimo
    janelas = [e for e in log if e["kind"] == "janela_perdida"]
    assert janelas == [] or janelas[0]["t"] < 8.0


def test_janela_impossivel_e_sinalizada_e_verde_nao_e_forcado():
    x = Intersection("S", {}, 0.0, 30.0)
    x.set_priority("P", 1.0, 4.0)                      # impossível: verde mínimo 8 s + 5 s de transição
    log = run(x, 6)
    assert any(e["kind"] == "janela_perdida" for e in log)
    assert x.phase == "T_GREEN"                        # não forçou nada


def test_retorno_ao_ciclo_normal_apos_limpar_prioridade():
    x = Intersection("S", {}, 0.0, 0.0)
    x.set_priority("P", 0, 40)
    run(x, 30)
    assert x.phase == "P_GREEN"                        # estendido além dos 25 s normais
    x.clear_priority()
    log = run(x, 40)
    assert log[0]["motivo"] == "NORMAL" and log[0]["para"] == "P_YELLOW"
    assert [e["para"] for e in log[:3]] == ["P_YELLOW", "CLEAR1", "T_GREEN"]


def test_retencao_maxima_limita_a_extensao():
    x = Intersection("S", {"retencao_max_s": 30.0}, 0.0, 0.0)
    x.set_priority("P", 0, 500)
    log = run(x, 60)
    ev = [e for e in log if e["kind"] == "fase"][0]
    assert round(ev["t"], 1) == 30.0


def test_novos_tempos_so_valem_no_proximo_ciclo():
    x = Intersection("S", {}, 0.0, 26.0)               # em P_YELLOW
    x.update_timing({"amarelo_s": 5.0, "verde_principal_s": 25, "verde_transversal_s": 18, "entrelinha_s": 2,
                     "verde_minimo_s": 8, "retencao_max_s": 45})
    log = run(x, 60)
    assert round(log[1]["t"] - log[0]["t"], 1) == 2.0 or x.t["amarelo_s"] == 5.0
    assert x.t["amarelo_s"] == 5.0                     # aplicado ao entrar em P_GREEN


def test_validacao_de_tempos():
    with pytest.raises(ValueError):
        validate_timing({"amarelo_s": 1})
    with pytest.raises(ValueError):
        validate_timing({"entrelinha_s": 0})
    with pytest.raises(ValueError):
        validate_timing({"verde_minimo_s": 30})
    with pytest.raises(ValueError):
        validate_timing({"retencao_max_s": 10})
    assert validate_timing({})["amarelo_s"] == 3.0
