import math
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


@pytest.fixture
def deterministic_road_data(monkeypatch):
    """Replace only the Overpass boundary; route planning and Dijkstra stay real."""
    from ondaverde import route_planner
    from ondaverde.geo import haversine_m

    def install(app):
        semaphores = app.extensions["ov"].world.semaforos

        def build_graph(origin, destination):
            start = (float(origin["lat"]), float(origin["lon"]))
            end = (float(destination["lat"]), float(destination["lon"]))
            scale_x = 111320 * math.cos(math.radians((start[0] + end[0]) / 2))
            start_xy = (start[1] * scale_x, start[0] * 110574)
            end_xy = (end[1] * scale_x, end[0] * 110574)
            midpoint = ((start_xy[0] + end_xy[0]) / 2, (start_xy[1] + end_xy[1]) / 2)
            candidates = [
                (math.hypot(semaphore["lon"] * scale_x - midpoint[0],
                            semaphore["lat"] * 110574 - midpoint[1]), semaphore)
                for semaphore in semaphores.values()
            ]
            anchors = {"start": f"L:{origin['id']}:start", "end": f"L:{destination['id']}:end"}
            points = [(anchors["start"], start)]
            if candidates:
                _, semaphore = min(candidates, key=lambda row: row[0])
                points.append((f"N:{semaphore['id']}", (semaphore["lat"], semaphore["lon"])))
            points.append((anchors["end"], end))
            graph = {}
            coords = dict(points)
            for (left, left_point), (right, right_point) in zip(points, points[1:]):
                street = semaphore["via_principal"] if candidates else "Rua de teste"
                edge = {"distance": haversine_m(*left_point, *right_point),
                        "speed_kmh": 36.0, "street": street}
                graph.setdefault(left, []).append({"to": right, **edge})
                graph.setdefault(right, []).append({"to": left, **edge})
            graph.setdefault(anchors["end"], [])
            return graph, coords, anchors

        monkeypatch.setattr(route_planner, "build_graph", build_graph)
    return install
