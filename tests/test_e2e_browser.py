"""Teste ponta a ponta REAL no navegador (Chromium/Playwright): central + painel da ambulância atualizando sozinhos.
É pulado se o Playwright/Chromium não estiver instalado."""
import time

import pytest

pytestmark = pytest.mark.browser
pw = pytest.importorskip("playwright.sync_api")

def test_fluxo_completo_no_navegador(live_server, deterministic_road_data):
    base, app = live_server
    deterministic_road_data(app)
    app.extensions["ov"].world.factor = 5.0          # este teste observa a rota curta (AMB-02) em andamento: 5x basta
    erros = []
    with pw.sync_playwright() as p:
        try:
            br = p.chromium.launch()
        except Exception as e:                                           # sem navegador instalado
            pytest.skip(f"Chromium indisponível: {e}")
        def hook(pg):
            pg.on("pageerror", lambda e: erros.append(str(e)))
            pg.on("console", lambda m: erros.append(m.text) if m.type == "error" and "ERR_" not in m.text else None)
        adm = br.new_context(viewport={"width": 1400, "height": 900}).new_page(); hook(adm)
        adm.goto(base + "/login"); adm.fill("#usuario", "admin"); adm.fill("#senha", "admin123"); adm.click("#fAdmin button[type=submit]")
        adm.wait_for_selector("#kpis .kpi")
        assert "NORMAL" in adm.inner_text(".state-badge")
        adm.select_option("#fAmb", "AMB-02"); adm.select_option("#fCall", "OCOR1"); adm.click("#btnStart")
        adm.wait_for_function("() => document.querySelector('#dispatchList').textContent.includes('AMB-02')")
        assert adm.locator(".atend[data-amb='AMB-02']").count() == 0
        # A chamada só vira atendimento quando a equipe a aceita.
        eq = br.new_context(viewport={"width": 1300, "height": 900}).new_page(); hook(eq)
        eq.goto(base + "/login"); eq.click("#tEquipe"); eq.fill("#codigo", "AMB-02"); eq.fill("#pin", "2222"); eq.click("#fEquipe button[type=submit]")
        eq.wait_for_url("**/ambulancia"); eq.wait_for_selector("#inbox [data-call-accept]")
        eq.click("#inbox [data-call-accept]")
        eq.wait_for_selector("#hero")
        adm.wait_for_selector('.atend[data-amb="AMB-02"]')
        # central atualiza sozinha: estado, contadores, posição e eventos
        adm.wait_for_function("() => document.querySelector('#kpis .kpi:nth-child(2) .v').textContent !== '0'", timeout=8000)
        v0 = adm.inner_text('.atend [data-f="rest"]'); time.sleep(2.5)
        assert adm.inner_text('.atend [data-f="rest"]') != v0
        assert adm.locator("#evList .ev").count() > 0
        eq.wait_for_function("() => document.querySelectorAll('#stops .stop-item').length > 0")
        d0 = eq.inner_text("#iPer"); time.sleep(2.5)
        assert eq.inner_text("#iPer") != d0 and eq.inner_text("#hNext").startswith("S")
        assert eq.locator("#evs .ev").count() >= 1
        assert eq.locator("#bPause").is_visible()
        # equipe não vê controles de semáforo nem de algoritmo
        assert eq.locator("text=prioridade manual").count() == 0
        eq.click("#bPause"); eq.wait_for_function("() => document.querySelector('#stat').textContent.includes('PAUSADO')", timeout=5000)
        eq.click("#bPause"); eq.wait_for_function("() => document.querySelector('#stat').textContent.includes('ANDAMENTO')", timeout=5000)
        br.close()
    assert not erros, erros


def test_responsividade_sem_rolagem_horizontal_e_menu_fecha_ao_tocar_fora(live_server):
    """Regressão: o selo 'modo demonstração' estourava a barra superior no celular (+159 px)."""
    base, app = live_server
    app.extensions["ov"].world.factor = 1.0
    with pw.sync_playwright() as p:
        try:
            br = p.chromium.launch()
        except Exception as e:
            pytest.skip(f"Chromium indisponível: {e}")
        for w, h in ((390, 844), (820, 1100), (1500, 950)):
            pg = br.new_context(viewport={"width": w, "height": h}).new_page()
            pg.goto(base + "/login"); pg.fill("#usuario", "admin"); pg.fill("#senha", "admin123"); pg.click("#fAdmin button[type=submit]")
            pg.wait_for_selector("#kpis .kpi")
            for v in ("central", "ambulancias", "rotas", "historico", "resultados"):
                if w < 900:
                    pg.click("#burger")
                pg.click(f"#nav a[data-id={v}]"); time.sleep(0.6)
                assert pg.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth") == 0, (w, v)
            if w < 900:
                pg.click("#burger"); pg.mouse.click(w - 20, h // 2)
                assert not pg.evaluate("() => document.querySelector('#side').classList.contains('open')")
        br.close()
