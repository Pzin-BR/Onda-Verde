# -*- coding: utf-8 -*-
"""Fábrica da aplicação Flask + laço de simulação em segundo plano."""
import os
import secrets
import threading
import time
from datetime import timedelta
from types import SimpleNamespace

from flask import Flask, redirect, send_from_directory, session

from . import config as C
from . import seed
from .api import bp as api_bp
from .database import Database
from .recorder import EventBus, Recorder
from .world import World

STATIC = os.path.join(C.BASE_DIR, "static")


class SnapshotCache:
    """Vários clientes SSE compartilham o mesmo snapshot enquanto o estado do mundo não mudar (versão)."""

    def __init__(self, world):
        self.w, self._c, self._lock = world, {}, threading.Lock()

    def get(self, only=None):
        ver = self.w.version
        with self._lock:
            hit = self._c.get(only)
            if hit and hit[0] == ver:
                return hit[1]
        snap = self.w.snapshot(only)
        with self._lock:
            self._c[only] = (ver, snap)
        return snap


class Runner(threading.Thread):
    """Avança a simulação continuamente — com ou sem tela aberta."""

    def __init__(self, world, stopping):
        super().__init__(daemon=True, name="simulacao")
        self.w, self.stopping = world, stopping
        self._last_err = 0.0

    def run(self):
        last, acc = time.monotonic(), 0.0
        while not self.stopping.is_set():
            time.sleep(C.TICK_REAL_S)
            now = time.monotonic()
            acc += min(now - last, 1.0) * self.w.factor
            last = now
            n = 0
            try:
                while acc >= C.STEP_S and n < 400:
                    self.w.step(C.STEP_S)
                    acc -= C.STEP_S
                    n += 1
            except Exception as e:  # a simulação não pode morrer por um erro isolado
                acc = 0.0
                if now - self._last_err > 5:
                    self._last_err = now
                    try:
                        self.w.emit("ERRO", f"Falha durante a simulação: {type(e).__name__}: {e}", "ERRO")
                    except Exception:
                        pass
            if acc > 3.0:
                acc = 0.0


def _secret():
    if os.environ.get("ONDA_VERDE_SECRET"):
        return os.environ["ONDA_VERDE_SECRET"]
    os.makedirs(C.DATA_DIR, exist_ok=True)
    if not os.path.exists(C.SECRET_FILE):
        with open(C.SECRET_FILE, "w") as fh:
            fh.write(secrets.token_hex(32))
        try:
            os.chmod(C.SECRET_FILE, 0o600)
        except OSError:
            pass
    return open(C.SECRET_FILE).read().strip()


CSP = ("default-src 'self'; img-src 'self' data: blob: https://*.googleapis.com https://*.gstatic.com *.google.com *.googleusercontent.com; "
       "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "script-src 'self' 'unsafe-inline' 'unsafe-eval' https://*.googleapis.com https://*.gstatic.com *.google.com blob:; "
       "connect-src 'self' https://*.googleapis.com https://*.gstatic.com *.google.com data: blob:; "
       "frame-src *.google.com; font-src 'self' https://fonts.gstatic.com; worker-src blob:; object-src 'none'; "
       "base-uri 'self'; form-action 'self'; frame-ancestors 'none'")


def create_app(db_path=None, start_runner=True, secret=None, env=None, admin_password=None):
    demo = ((env or C.ENV) != "production")
    app = Flask(__name__, static_folder=STATIC, static_url_path="/static")
    app.config.update(SECRET_KEY=secret or _secret(), SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                      SESSION_COOKIE_SECURE=C.COOKIE_SECURE, PERMANENT_SESSION_LIFETIME=timedelta(hours=C.SESSION_HOURS),
                      MAX_CONTENT_LENGTH=256 * 1024, SEND_FILE_MAX_AGE_DEFAULT=0, JSON_AS_ASCII=False)
    db = Database(db_path or C.DB_PATH)
    seed.seed_if_empty(db, demo=demo, admin_password=admin_password)
    db.interrupt_orphans()
    db.purge_idle(C.IDLE_RETENTION_DAYS)
    bus = EventBus()
    rec = Recorder(db, bus, "SIMULACAO")
    world = World(db, rec)
    world.event_count = db.query_one("SELECT COUNT(*) AS n FROM eventos WHERE origem='LIVE'")["n"]
    stopping = threading.Event()
    ctx = SimpleNamespace(db=db, world=world, bus=bus, rec=rec, cache=SnapshotCache(world), stopping=stopping, runner=None,
                          demo=demo)
    app.extensions["ov"] = ctx
    world.emit("SISTEMA_INICIADO", f"Sistema Onda Verde iniciado ({'modo DEMONSTRAÇÃO local' if demo else 'modo produção'}): "
                                   f"{len(world.semaforos)} cruzamento(s), {len(world.routes)} rota(s) de referência.", "SUCESSO")
    if start_runner:
        ctx.runner = Runner(world, stopping)
        ctx.runner.start()
    app.register_blueprint(api_bp)

    @app.after_request
    def security_headers(resp):
        resp.headers["Content-Security-Policy"] = CSP
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if resp.mimetype in ("application/json", "text/html", "text/event-stream") or resp.mimetype == "text/csv":
            resp.headers["Cache-Control"] = "no-store"
        return resp

    def page(name):
        return send_from_directory(STATIC, name)

    @app.get("/")
    def index():
        if "papel" not in session:
            return redirect("/login")
        return redirect("/ambulancia") if session["papel"] == "EQUIPE" else page("index.html")

    @app.get("/ambulancia")
    def ambulancia():
        return page("ambulancia.html") if "papel" in session else redirect("/login")

    @app.get("/login")
    def login():
        return page("login.html")

    @app.get("/health")
    def health():
        return {"status": "ok", "t_sim": round(world.t, 1)}

    return app
