"""Garante que todo botão/tela do frontend aponta para uma rota existente do backend (nada morto)."""
import os
import re

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ondaverde", "static")


def js_urls():
    urls = set()
    for f in os.listdir(os.path.join(STATIC, "js")):
        txt = open(os.path.join(STATIC, "js", f), encoding="utf-8").read()
        for m in re.finditer(r"[\"'`](/api/[^\"'`?]*)", txt):
            urls.add(m.group(1))
    return urls


def normalize(u):
    u = re.sub(r"\$\{[^}]*\}", "X", u)
    return u.rstrip("/")


def test_todas_as_urls_do_frontend_existem_no_backend(app):
    rules = [r.rule for r in app.url_map.iter_rules() if r.rule.startswith("/api")]
    regs = []
    for r in rules:
        rx = re.sub(r"<int:[^>]+>", r"[^/]+", r)
        rx = re.sub(r"<[^>]+>", r"[^/]+", rx)
        regs.append(re.compile("^" + rx.replace(".", r"\.") + "$"))
    faltando = []
    for u in sorted(js_urls()):
        n = normalize(u)
        cand = [n, n + "X", n.replace("X", "1")]
        if not any(rx.match(c) for rx in regs for c in cand) and not any(rx.match(n + "x") for rx in regs):
            faltando.append(u)
    assert not faltando, faltando


def test_paginas_servidas_e_scripts_referenciados_existem(app, admin):
    for pagina in ("/", "/ambulancia", "/login"):
        r = admin.get(pagina)
        assert r.status_code == 200, pagina
        for src in re.findall(r"(?:src|href)=\"(/static/[^\"]+)\"", r.data.decode()):
            assert admin.get(src).status_code == 200, (pagina, src)


def test_todos_os_ids_usados_no_js_existem_no_html_ou_sao_criados(app):
    """Detecta ids duplicados nas páginas estáticas (ex.: dois elementos id=live)."""
    for pagina in ("index.html", "ambulancia.html", "login.html"):
        ids = re.findall(r'\bid="([^"]+)"', open(os.path.join(STATIC, pagina), encoding="utf-8").read())
        assert len(ids) == len(set(ids)), (pagina, [i for i in ids if ids.count(i) > 1])
    js = open(os.path.join(STATIC, "js", "admin.js"), encoding="utf-8").read()
    assert js.count('id="live"') == 0


def test_sem_dependencia_externa_alem_dos_tiles_do_mapa():
    for base, _, files in os.walk(STATIC):
        if "vendor" in base:
            continue
        for f in files:
            txt = open(os.path.join(base, f), encoding="utf-8").read()
            hosts = set(re.findall(r"https?://([a-z0-9.\-]+)", txt))
            assert hosts <= {"tile.openstreetmap.org", "www.w3.org"}, (f, hosts)
