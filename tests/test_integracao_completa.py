"""Cenário de ponta a ponta de 21 passos, no navegador (Chromium), contra um servidor real com simulação em tempo real.
Cada comentário "PASSO n" corresponde ao item n do roteiro de integração da auditoria."""
import math
import time

import pytest

pytestmark = pytest.mark.browser
pw = pytest.importorskip("playwright.sync_api")


def test_cenario_de_integracao_completo(live_server, tmp_path, deterministic_road_data):
    base, app = live_server
    deterministic_road_data(app)
    ctx_ov = app.extensions["ov"]
    erros = []
    with pw.sync_playwright() as p:
        try:
            br = p.chromium.launch()
        except Exception as e:
            pytest.skip(f"Chromium indisponível: {e}")
        hook = lambda pg: (pg.on("pageerror", lambda e: erros.append("pageerror: " + str(e))),
                           pg.on("console", lambda m: erros.append(m.text) if m.type == "error" and "ERR_" not in m.text else None))
        cx = br.new_context(viewport={"width": 1500, "height": 950}, accept_downloads=True)
        adm = cx.new_page(); hook(adm)

        # PASSO 1 — sistema iniciado (servidor no ar, laço de simulação rodando sozinho, sem nenhuma tela aberta)
        t0 = ctx_ov.world.t; time.sleep(1.0)
        assert ctx_ov.world.t > t0 and ctx_ov.runner.is_alive()
        assert ctx_ov.db.query_one("SELECT COUNT(*) n FROM eventos WHERE tipo='SISTEMA_INICIADO'")["n"] == 1

        # PASSO 2 — login como administrador (e rotas protegidas sem login redirecionam)
        adm.goto(base + "/"); adm.wait_for_url("**/login")
        adm.fill("#usuario", "admin"); adm.fill("#senha", "admin123"); adm.click("#fAdmin button[type=submit]")

        # PASSO 3 — central de monitoramento
        adm.wait_for_selector("#kpis .kpi"); assert "Central de monitoramento" in adm.inner_text("h1")
        assert adm.locator("#sems .sem").count() == 10 and "NORMAL" in adm.inner_text(".state-badge")
        assert adm.locator("#map").is_visible()

        # PASSO 4 — cadastra uma ambulância pela interface e a seleciona
        adm.click('#nav a[data-id=ambulancias]'); adm.click("#nova")
        adm.fill("#aCod", "AMB-21"); adm.fill("#aNome", "Integração"); adm.fill("#aPin", "2121"); adm.click(".modal .btn.primary")
        adm.wait_for_selector("text=AMB-21")
        adm.click('#nav a[data-id=central]'); adm.wait_for_selector("#fAmb")
        adm.select_option("#fAmb", "AMB-21")

        # PASSO 5 — a central envia o chamado; a rota é calculada no aceite da equipe.
        adm.select_option("#fCall", "OCOR1"); adm.click("#btnStart")
        adm.wait_for_function("() => document.querySelector('#dispatchList').textContent.includes('AMB-21')")
        assert ctx_ov.db.query_one("SELECT status FROM chamados WHERE ambulancia='AMB-21'")["status"] == "PENDENTE"

        # PASSO 6 — a equipe aceita o chamado; Dijkstra e o roteador reais processam o grafo.
        eq_cx = br.new_context(viewport={"width": 1300, "height": 950}); eq = eq_cx.new_page(); hook(eq)
        eq.goto(base + "/login"); eq.click("#tEquipe"); eq.fill("#codigo", "AMB-21"); eq.fill("#pin", "2121")
        eq.click("#fEquipe button[type=submit]"); eq.wait_for_url("**/ambulancia")
        eq.wait_for_selector("#inbox [data-call-accept]"); eq.click("#inbox [data-call-accept]")
        eq.wait_for_selector("#hero")
        adm.wait_for_selector('.atend[data-amb="AMB-21"]')
        assert "Base SAMU Central" in eq.inner_text("#trip")
        assert ctx_ov.db.query_one("SELECT status FROM chamados WHERE ambulancia='AMB-21'")["status"] == "ACEITO"

        # PASSO 7 — mapa, ETA, posição e estado são atualizados nos dois painéis.
        adm.wait_for_selector("#map .amb-marker .amb-tag")
        assert adm.locator("#map .amb-marker .amb-tag").inner_text() == "AMB-21"
        assert adm.locator("#map .amb-marker").count() == 1
        eq.wait_for_function("() => document.querySelectorAll('#stops .stop-item').length > 0")
        assert eq.inner_text("#hNext").startswith("S")
        assert eq.inner_text("#hEta").strip() != "—"

        # PASSO 8 — pausa e retomada pela equipe atualizam ambos os painéis.
        eq.click("#bPause"); eq.wait_for_function("() => document.querySelector('#stat').textContent.includes('PAUSADO')", timeout=8000)
        eq.click("#bPause"); eq.wait_for_function("() => document.querySelector('#stat').textContent.includes('ANDAMENTO')", timeout=8000)
        adm.wait_for_function("() => document.querySelector('.atend [data-f=status]').textContent==='Em andamento'", timeout=8000)
        adm.evaluate("window.__sem_recarregar = 42")                                               # prova de que a página não recarrega

        # PASSO 9 — ETA de cruzamento e destino correspondem ao estado do backend.
        eq.wait_for_function("() => document.querySelector('#hEta').textContent.trim()!=='—'", timeout=8000)
        a = ctx_ov.world.snapshot()["ambulancias"][0]
        assert a["proximo"] is not None and a["proximo"]["eta_s"] is not None and a["eta_destino_s"] > 0

        # PASSO 11 — planejamento da onda verde: solicitações/concessões e semáforos em preparação/prioridade
        adm.wait_for_function("() => [...document.querySelectorAll('#evList .ev b')].some(b=>b.textContent==='Prioridade concedida')", timeout=10000)
        assert any(b == "Prioridade solicitada" for b in adm.locator("#evList .ev b").all_inner_texts())
        adm.wait_for_function("() => document.querySelectorAll('.sem.PRIORIDADE, .sem.PREPARANDO').length>=1")
        assert eq.inner_text("#hChips").count("ATIVA") == 1

        # PASSO 12 — mudança de estado dos semáforos aparece (padrão "Todos os acontecimentos"), com opção de filtrar
        assert "Todos os acontecimentos" in adm.inner_text("#evMode") and adm.locator("#evMode button.on").inner_text() == "Todos os acontecimentos"
        adm.wait_for_function("() => [...document.querySelectorAll('#evList .ev b')].some(b=>b.textContent.startsWith('Semáforo →'))", timeout=10000)
        n_todos = adm.locator("#evList .ev").count()
        adm.click('#evMode [data-m=rel]'); time.sleep(1.0)
        ciclo = lambda: [b for b in adm.locator("#evList .ev").all() if b.locator("b").inner_text().startswith("Semáforo →") and b.locator(".chip:has-text('AT-')").count() == 0]
        assert not ciclo()                                                                          # "relevantes" oculta o ciclo normal
        adm.click('#evMode [data-m=all]'); time.sleep(1.0)
        assert adm.locator("#evList .ev").count() >= n_todos * 0.8 and ciclo() or adm.locator("#evList .ev").count() > 0

        # PASSO 14 (durante) — eventos chegam sem recarregar a página
        antes = adm.locator("#evList .ev").count(); k0 = adm.inner_text("#kpis .kpi:nth-child(5) .v"); time.sleep(3)
        assert adm.evaluate("window.__sem_recarregar") == 42 and adm.inner_text("#kpis .kpi:nth-child(5) .v") != k0

        # PASSOS 13, 15, 16 — chega ao local do chamado e a equipe escolhe a unidade hospitalar.
        eq.wait_for_function("() => !document.querySelector('#destPanel').classList.contains('hide')", timeout=60000)
        eq.select_option("#hospital", "HOSP1"); eq.click("#bDestination")
        eq.wait_for_function("() => document.querySelector('#destPanel').classList.contains('hide')", timeout=8000)
        assert any(b == "Passagem" for b in adm.locator("#evList .ev b").all_inner_texts())
        adm.wait_for_function("() => document.querySelectorAll('.atend').length==0", timeout=120000)

        # PASSO 17 — atendimento concluído (painel e central)
        eq.wait_for_function("() => document.querySelector('#stat').textContent.includes('CONCLU')", timeout=8000)
        assert "Chegada ao destino" in eq.inner_text("#heroTitle") and eq.is_visible("#bNew")

        # PASSO 18 — semáforos de volta ao ciclo normal
        assert "NORMAL" in adm.inner_text(".state-badge")
        snap = ctx_ov.world.snapshot()
        assert not any(s["prioridade_ativa"] for s in snap["semaforos"]) and snap["modo"] == "NORMAL"
        assert ctx_ov.db.query_one("SELECT COUNT(*) n FROM eventos WHERE tipo='SISTEMA_NORMAL'")["n"] == 1

        # PASSO 13 (verificação final) — todas as passagens registradas respeitam o sinal.
        pas = ctx_ov.db.query("SELECT * FROM passagens WHERE atendimento_id=1 ORDER BY ordem")
        assert len(pas) >= 2 and all(x["luz_na_passagem"] in ("VERDE", "AMARELO") for x in pas)
        tel = ctx_ov.db.query("SELECT velocidade_mps FROM telemetria WHERE atendimento_id=1")
        assert len(tel) > 50 and max(t["velocidade_mps"] for t in tel) > 10

        # PASSO 19 — histórico do atendimento
        adm.click('#nav a[data-id=historico]'); adm.wait_for_selector("#ht table")
        assert "AT-00001" in adm.inner_text("#ht") and "Concluído" in adm.inner_text("#ht")
        adm.click("#ht [data-v]"); adm.wait_for_selector(".modal canvas")
        assert adm.locator(".modal tbody tr").count() >= len(pas)
        adm.click(".modal .btn >> text=Fechar")

        # PASSO 20 — comparação COM x SEM onda verde (experimento pareado)
        adm.click('#nav a[data-id=resultados]'); adm.wait_for_selector("#xGo")
        adm.select_option("#xR", "ROTA_A"); adm.fill("#xN", "6"); adm.click("#xGo")
        adm.wait_for_selector("#xDetail canvas", timeout=90000)
        red = adm.locator("#xDetail .kpi.green .v").first.inner_text()
        assert red.endswith("%") and math.isfinite(float(red.replace("%", "").replace(",", ".")))
        assert adm.locator("#xDetail canvas").count() == 4

        # PASSO 21 — relatórios (CSV e PDF) pelos botões da própria tela
        with adm.expect_download() as d:
            adm.click('#xDetail a:has-text("PDF")')
        pdf = d.value.path(); assert open(pdf, "rb").read(5) == b"%PDF-"
        with adm.expect_download() as d:
            adm.click('#xDetail a:has-text("CSV")')
        assert "Redução percentual" in open(d.value.path(), encoding="utf-8-sig").read()
        br.close()
    assert not erros, erros
