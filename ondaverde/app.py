# -*- coding: utf-8 -*-
"""Fábrica da aplicação Flask + laço de simulação em segundo plano."""
import os
import secrets
import threading
import time
import atexit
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
_ACTIVE_RUNNER = None
_RUNNER_LOCK = threading.Lock()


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
    os.makedirs(C.DATA_DIR, mode=0o700, exist_ok=True)
    if not os.path.exists(C.SECRET_FILE):
        temp_file = f"{C.SECRET_FILE}.{os.getpid()}.tmp"
        with open(temp_file, "x", encoding="ascii") as fh:
            fh.write(secrets.token_hex(32))
        try:
            os.chmod(temp_file, 0o600)
        except OSError:
            pass
        try:
            os.link(temp_file, C.SECRET_FILE)
        except FileExistsError:
            pass
        finally:
            try:
                os.unlink(temp_file)
            except FileNotFoundError:
                pass
    with open(C.SECRET_FILE, encoding="ascii") as fh:
        value = fh.read().strip()
    if len(value) < 32:
        raise RuntimeError("A chave de sessão armazenada em disco é inválida.")
    return value


CSP = ("default-src 'self'; img-src 'self' data: blob: https://basemaps.cartocdn.com https://*.tile.openstreetmap.org; "
       "style-src 'self' 'unsafe-inline'; "
       "script-src 'self'; "
       "connect-src 'self' https://basemaps.cartocdn.com; "
       "font-src 'self'; worker-src blob:; object-src 'none'; "
       "base-uri 'self'; form-action 'self'; frame-ancestors 'none'")


def create_app(db_path=None, start_runner=True, secret=None, env=None, admin_password=None):
    demo = ((env or C.ENV) != "production")
    app = Flask(__name__, static_folder=STATIC, static_url_path="/static")
    app.config.update(SECRET_KEY=secret or _secret(), SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                      SESSION_COOKIE_SECURE=(C.COOKIE_SECURE or not demo),
                      PERMANENT_SESSION_LIFETIME=timedelta(hours=C.SESSION_HOURS),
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
        global _ACTIVE_RUNNER
        with _RUNNER_LOCK:
            if _ACTIVE_RUNNER is None or not _ACTIVE_RUNNER.is_alive():
                ctx.runner = Runner(world, stopping)
                ctx.runner.start()
                _ACTIVE_RUNNER = ctx.runner

    def shutdown_runner():
        stopping.set()
        if ctx.runner is not None:
            ctx.runner.join(timeout=2.0)

    atexit.register(shutdown_runner)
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
        try:
            db.query_one("SELECT 1 AS ok")
        except Exception:
            app.logger.exception("Health check: SQLite indisponivel")
            return {"status": "error"}, 503
        if ctx.runner is not None and not ctx.runner.is_alive():
            app.logger.error("Health check: simulacao interrompida")
            return {"status": "error"}, 503
        return {"status": "ok"}

    return app
