import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ondaverde import seed                      # noqa: E402
from ondaverde.app import create_app            # noqa: E402
from ondaverde.database import Database          # noqa: E402
from ondaverde.recorder import Recorder          # noqa: E402
from ondaverde.world import World                # noqa: E402

H = {"X-Requested-With": "ondaverde"}


@pytest.fixture
def db():
    d = Database(":memory:")
    seed.seed_if_empty(d)
    return d


@pytest.fixture
def make_world(db):
    """Fábrica de mundos headless com eventos guardados em memória."""
    def _make(offsets=None, origem="SIMULACAO"):
        rec = Recorder(db, None, origem, persist_events=False, persist_phase=False, persist_eta=False)
        rec.keep_memory = True
        return World(db, rec, offsets=offsets)
    return _make


def types(w, *names):
    return [e for e in w.rec.memory if e["tipo"] in names]


@pytest.fixture
def app(tmp_path):
    a = create_app(str(tmp_path / "t.db"), start_runner=False, secret="test")
    yield a
    a.extensions["ov"].stopping.set()
    a.extensions["ov"].db.close()


@pytest.fixture
def ctx(app):
    return app.extensions["ov"]


@pytest.fixture
def admin(app):
    c = app.test_client()
    r = c.post("/api/auth/login", json={"tipo": "ADMIN", "usuario": "admin", "senha": "admin123"}, headers=H)
    assert r.status_code == 200
    return c


def crew(app, codigo="AMB-01", pin="1111"):
    c = app.test_client()
    r = c.post("/api/auth/login", json={"tipo": "EQUIPE", "codigo": codigo, "pin": pin}, headers=H)
    assert r.status_code == 200, r.json
    return c


@pytest.fixture
def live_server(tmp_path):
    """Servidor REAL (Werkzeug em thread, laço de simulação ativo a 10x) para os testes de navegador."""
    import threading
    from werkzeug.serving import make_server
    a = create_app(str(tmp_path / "live.db"), start_runner=True, secret="e2e")
    a.extensions["ov"].world.factor = 10.0
    srv = make_server("127.0.0.1", 0, a, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}", a
    a.extensions["ov"].stopping.set()
    srv.shutdown()
