"""Auditoria de segurança: credenciais, hash, perfis, sessão, cabeçalhos, validação de entrada."""
import os
import re
import subprocess
import sys

import pytest

from conftest import H, crew
from ondaverde import api, seed
from ondaverde.app import create_app
from ondaverde.database import Database

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "ondaverde", "static")


def login(app, usuario="admin", senha="admin123"):
    c = app.test_client()
    return c, c.post("/api/auth/login", json={"tipo": "ADMIN", "usuario": usuario, "senha": senha}, headers=H)


# ---------------------------------------------------------------- credenciais padrão x produção
def test_modo_local_cria_admin_e_ambulancias_de_demonstracao(tmp_path):
    a = create_app(str(tmp_path / "l.db"), start_runner=False, secret="x", env="local")
    assert a.extensions["ov"].demo is True
    assert login(a)[1].status_code == 200
    assert len(a.extensions["ov"].db.list_ambulancias()) == 3


def test_modo_producao_exige_senha_do_admin_e_nao_cria_credenciais_padrao(tmp_path):
    with pytest.raises(RuntimeError, match="defina ONDA_VERDE_ADMIN_PASSWORD"):
        create_app(str(tmp_path / "p1.db"), start_runner=False, secret="x", env="production")
    with pytest.raises(RuntimeError, match="10"):
        create_app(str(tmp_path / "p2.db"), start_runner=False, secret="x", env="production", admin_password="curta")
    a = create_app(str(tmp_path / "p3.db"), start_runner=False, secret="x", env="production", admin_password="Senha-Forte-2026")
    assert not a.extensions["ov"].demo
    assert login(a, senha="admin123")[1].status_code == 401                          # a senha de demonstração NÃO existe aqui
    c, r = login(a, senha="Senha-Forte-2026")
    assert r.status_code == 200 and r.json["modo"] == "production" and "senha_padrao" not in r.json
    assert a.extensions["ov"].db.list_ambulancias() == []                            # sem PINs de demonstração
    assert c.get("/api/auth/config").json == {"demo": False}
    for pin in ("1111", "2222", "3333"):
        assert a.test_client().post("/api/auth/login", json={"tipo": "EQUIPE", "codigo": "AMB-01", "pin": pin}, headers=H).status_code == 401


def test_senha_do_admin_pode_vir_do_ambiente_mesmo_em_modo_local(tmp_path):
    a = create_app(str(tmp_path / "e.db"), start_runner=False, secret="x", env="local", admin_password="OutraSenhaLonga1")
    assert login(a, senha="admin123")[1].status_code == 401 and login(a, senha="OutraSenhaLonga1")[1].status_code == 200


def test_run_py_recusa_modo_demo_fora_do_loopback_e_producao_sem_senha(tmp_path):
    base = {**os.environ, "ONDA_VERDE_DATA": str(tmp_path / "d"), "PYTHONPATH": ROOT}
    for k in ("ONDA_VERDE_ADMIN_PASSWORD", "ONDA_VERDE_ALLOW_DEMO_REMOTE"):
        base.pop(k, None)
    r = subprocess.run([sys.executable, "run.py"], cwd=ROOT, capture_output=True, text=True, timeout=30,
                       env={**base, "ONDA_VERDE_HOST": "0.0.0.0", "ONDA_VERDE_ENV": "local"})
    assert r.returncode != 0 and "127.0.0.1" in (r.stdout + r.stderr)
    r = subprocess.run([sys.executable, "run.py"], cwd=ROOT, capture_output=True, text=True, timeout=30,
                       env={**base, "ONDA_VERDE_ENV": "production", "ONDA_VERDE_HOST": "127.0.0.1"})
    assert r.returncode != 0 and "ONDA_VERDE_ADMIN_PASSWORD" in (r.stdout + r.stderr)


# ---------------------------------------------------------------- hash, sem texto puro, sem exposição
def test_senhas_e_pins_so_existem_como_hash(app, ctx):
    u = ctx.db.query_one("SELECT senha_hash FROM usuarios")
    assert u["senha_hash"].split("$")[0] in ("scrypt:32768:8:1", "pbkdf2:sha256") or u["senha_hash"].startswith(("scrypt", "pbkdf2"))
    assert "admin123" not in u["senha_hash"]
    for a in ctx.db.query("SELECT pin_hash FROM ambulancias"):
        assert a["pin_hash"].startswith(("scrypt", "pbkdf2")) and not re.fullmatch(r"\d{4,8}", a["pin_hash"])
    ctx.db.conn.execute("PRAGMA wal_checkpoint(FULL)")
    dados = open(ctx.db.path, "rb").read()
    assert b"admin123" not in dados


def test_api_nunca_devolve_hash_nem_senha_nem_pin(admin):
    for url in ("/api/ambulancias", "/api/auth/me", "/api/auth/config", "/api/estado", "/api/semaforos", "/api/rotas", "/api/locais"):
        txt = admin.get(url).get_data(as_text=True).lower()
        assert "pin_hash" not in txt and "senha_hash" not in txt and "scrypt" not in txt and "admin123" not in txt, url


def test_frontend_e_repositorio_nao_embutem_credenciais():
    pin_demo = re.compile(r"AMB-0\d\W{0,12}\b(1111|2222|3333)\b")
    for base, _, files in os.walk(STATIC):
        if "vendor" in base:
            continue
        for f in files:
            txt = open(os.path.join(base, f), encoding="utf-8").read()
            assert "admin123" not in txt and not pin_demo.search(txt), f
    env = open(os.path.join(ROOT, ".env.example"), encoding="utf-8").read()
    assert "ONDA_VERDE_ENV" in env and "admin123" not in env
    assert not re.search(r"^ONDA_VERDE_(SECRET|ADMIN_PASSWORD)=\S+", env, re.M)             # sem segredos preenchidos
    assert ".env" in open(os.path.join(ROOT, ".gitignore"), encoding="utf-8").read().splitlines()


def test_paginas_nao_tem_script_inline_nem_handlers_inline():
    for page in ("index.html", "ambulancia.html", "login.html"):
        txt = open(os.path.join(STATIC, page), encoding="utf-8").read()
        assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", txt), page
        assert not re.search(r"\son(click|load|error|submit|change)\s*=", txt, re.I), page


# ---------------------------------------------------------------- cabeçalhos e sessão
def test_cabecalhos_de_seguranca(app, admin):
    for r in (app.test_client().get("/login"), admin.get("/api/estado"), admin.get("/")):
        h = r.headers
        csp = h["Content-Security-Policy"]
        assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp and "object-src 'none'" in csp
        assert "https://basemaps.cartocdn.com" in csp.split("img-src")[1].split(";")[0]
        assert "'unsafe-inline'" not in csp.split("script-src")[1].split(";")[0]
        assert h["X-Content-Type-Options"] == "nosniff" and h["X-Frame-Options"] == "DENY"
        assert h["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "no-store" in admin.get("/api/estado").headers["Cache-Control"]


def test_cookie_de_sessao_httponly_samesite_e_com_validade(app):
    r = login(app)[1]
    ck = r.headers.get("Set-Cookie")
    assert "HttpOnly" in ck and "SameSite=Lax" in ck and re.search(r"Expires=|Max-Age=", ck)
    assert app.config["PERMANENT_SESSION_LIFETIME"].total_seconds() > 0


def test_cookie_de_sessao_tem_secure_em_producao(tmp_path, monkeypatch):
    from ondaverde import config as C

    monkeypatch.setattr(C, "COOKIE_SECURE", False)
    monkeypatch.setattr(C, "ADMIN_USER", "audit_admin")
    app = create_app(str(tmp_path / "production.db"), start_runner=False, secret="test", env="production",
                     admin_password="Audit-Password-2026")
    try:
        assert app.config["SESSION_COOKIE_SECURE"] is True
        response = app.test_client().post(
            "/api/auth/login",
            json={"tipo": "ADMIN", "usuario": "audit_admin", "senha": "Audit-Password-2026"},
            headers=H,
        )
        assert response.status_code == 200
        assert "Secure" in response.headers["Set-Cookie"]
    finally:
        app.extensions["ov"].stopping.set()
        app.extensions["ov"].db.close()


def test_logout_encerra_a_sessao(admin):
    assert admin.get("/api/estado").status_code == 200
    admin.post("/api/auth/logout", headers=H)
    assert admin.get("/api/estado").status_code == 401


def test_corpo_gigante_e_recusado_e_json_invalido_nao_derruba(admin):
    assert admin.post("/api/ambulancias", data="x" * (300 * 1024), content_type="application/json", headers=H).status_code == 413
    assert admin.post("/api/ambulancias", data="{nao é json", content_type="application/json", headers=H).status_code == 400
    assert admin.post("/api/ambulancias", json=[1, 2], headers=H).status_code == 400
    assert admin.post("/api/semaforos", json={"lat": "NaN", "lon": 0}, headers=H).status_code == 400
    assert admin.post("/api/semaforos", json={"lat": 1e400, "lon": 0}, headers=H).status_code == 400


def test_xss_no_cadastro_e_guardado_como_texto_e_a_interface_escapa(admin):
    r = admin.post("/api/ambulancias", json={"codigo": "XSS-1", "nome": "<img src=x onerror=alert(1)>", "pin": "1234"}, headers=H)
    assert r.status_code == 201 and r.json["nome"] == "<img src=x onerror=alert(1)>"       # dado preservado como texto
    js = open(os.path.join(STATIC, "js", "admin.js"), encoding="utf-8").read()
    assert "esc(a.nome" in js                                                               # e escapado ao renderizar
    for f in os.listdir(os.path.join(STATIC, "js")):
        txt = open(os.path.join(STATIC, "js", f), encoding="utf-8").read()
        assert "eval(" not in txt and "document.write(" not in txt


# ---------------------------------------------------------------- troca de senha e perfis
def test_troca_de_senha_do_admin(app):
    c, r = login(app)
    assert r.json["senha_padrao"] is True and c.get("/api/auth/me").json["senha_padrao"] is True
    assert c.post("/api/auth/senha", json={"atual": "errada", "nova": "NovaSenha-12345"}, headers=H).status_code == 403
    assert c.post("/api/auth/senha", json={"atual": "admin123", "nova": "curta"}, headers=H).status_code == 400
    assert c.post("/api/auth/senha", json={"atual": "admin123", "nova": "admin123"}, headers=H).status_code == 400
    assert c.post("/api/auth/senha", json={"atual": "admin123", "nova": "NovaSenha-12345"}, headers=H).status_code == 200
    assert c.get("/api/auth/me").json["senha_padrao"] is False
    assert login(app, senha="admin123")[1].status_code == 401
    assert login(app, senha="NovaSenha-12345")[1].status_code == 200


def test_equipe_nao_troca_senha_nem_acessa_funcoes_administrativas(app):
    e = crew(app)
    r = e.post("/api/auth/senha", json={"atual": "x", "nova": "NovaSenha-12345"}, headers=H)
    assert r.status_code == 403 and "permissão" in r.json["erro"]                    # barrado pelo PERFIL, não por senha errada
    for method, url in (("get", "/api/metricas/painel"), ("get", "/api/experimentos"), ("get", "/api/relatorios/geral.csv"),
                        ("post", "/api/locais"), ("put", "/api/locais/BASE"), ("delete", "/api/semaforos/S1"),
                        ("put", "/api/ambulancias/AMB-02")):
        r = getattr(e, method)(url, json={}, headers=H) if method != "get" else e.get(url)
        assert r.status_code == 403, url


def test_limite_de_tentativas_por_conta_e_zera_apos_sucesso(app):
    api._fails.clear()
    c = app.test_client()
    for _ in range(8):                                   # política documentada: 8 falhas por minuto
        assert c.post("/api/auth/login", json={"tipo": "EQUIPE", "codigo": "AMB-03", "pin": "0000"}, headers=H).status_code == 401
    assert c.post("/api/auth/login", json={"tipo": "EQUIPE", "codigo": "AMB-03", "pin": "3333"}, headers=H).status_code == 429   # PIN certo, mas bloqueado
    api._fails.clear()
    assert c.post("/api/auth/login", json={"tipo": "EQUIPE", "codigo": "AMB-03", "pin": "3333"}, headers=H).status_code == 200
    assert not api._fails


def test_operacoes_sensiveis_exigem_login_e_perfil_em_todas_as_rotas(app):
    """Varre TODAS as rotas da API: sem sessão, só as 3 públicas respondem diferente de 401."""
    publicas = {"/api/auth/login", "/api/auth/logout", "/api/auth/config", "/api/auth/me"}
    c = app.test_client()
    abertas = []
    for rule in app.url_map.iter_rules():
        if not rule.rule.startswith("/api") or rule.rule in publicas:
            continue
        url = re.sub(r"<(?:int:)?\w+>", "1", rule.rule)
        for m in rule.methods - {"HEAD", "OPTIONS"}:
            r = c.open(url, method=m, json={}, headers=H)
            if r.status_code != 401:
                abertas.append((m, rule.rule, r.status_code))
    assert not abertas, abertas
