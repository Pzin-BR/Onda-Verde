from types import SimpleNamespace

import pytest

from ondaverde import route_planner
from ondaverde.geo import haversine_m
from ondaverde.road_graph import nearest_road_nodes


def test_s8_lane_nodes_are_one_signal_and_one_route_stop(monkeypatch):
    semaphore = {
        "id": "S8",
        "nome": "Av. Presidente Vargas x R. Gen. João Téles",
        "lat": -31.3245054,
        "lon": -54.1020269,
        "via_principal": "Av. Presidente Vargas",
        "via_transversal": "R. Gen. João Téles",
        "georef": "REAL",
    }
    node_coordinates = {
        "N:6784353414": (-31.324514, -54.1020494),
        "N:6784353644": (-31.324509, -54.1019813),
        "N:6784353415": (-31.3245851, -54.1020377),
        "N:2439091247": (-31.3245801, -54.1019696),
    }
    world = SimpleNamespace(semaforos={"S8": semaphore}, engine=SimpleNamespace(x={}))
    anchors = {"start": "L:ORIGEM:start", "end": "L:DESTINO:end"}
    coords = {
        **node_coordinates,
        anchors["start"]: (-31.3245, -54.104),
        anchors["end"]: (-31.3245, -54.100),
    }
    graph = {
        anchors["start"]: [{"to": "N:6784353644", "distance": 100, "speed_kmh": 36,
                            "street": "Rua General João Teles"}],
        "N:6784353644": [{"to": "N:6784353414", "distance": 5, "speed_kmh": 36,
                           "street": "Avenida Presidente Vargas"}],
        "N:6784353414": [{"to": anchors["end"], "distance": 100, "speed_kmh": 36,
                           "street": "Avenida Presidente Vargas"}],
        anchors["end"]: [],
    }
    monkeypatch.setattr(route_planner, "build_graph", lambda *_args: (graph, coords, anchors))

    route = route_planner._build_leg(
        world,
        {"id": "ORIGEM", "nome": "Origem", "lat": -31.3245, "lon": -54.104, "georef": "REAL"},
        {"id": "DESTINO", "nome": "Destino", "lat": -31.3245, "lon": -54.100, "georef": "REAL"},
    )

    mapped = nearest_road_nodes(node_coordinates, {"S8": semaphore})
    assert set(mapped) == set(node_coordinates)
    assert len(route["paradas"]) == 1
    assert route["paradas"][0]["semaforo_id"] == "S8"
    assert [point["kind"] for point in route["trajeto"]].count("semaforo") == 1
    assert route["trajeto"][2]["kind"] == "via"
    assert haversine_m(*node_coordinates["N:6784353414"], *node_coordinates["N:6784353644"]) < 10


def test_dijkstra_charges_one_wait_when_path_uses_two_lane_nodes(monkeypatch):
    world = SimpleNamespace(engine=SimpleNamespace(x={}))
    semaphore = {"id": "S8", "via_principal": "Av. Presidente Vargas",
                 "via_transversal": "R. Gen. João Téles"}
    graph = {
        "start": [{"to": "N:one", "distance": 10, "speed_kmh": 36, "street": "Rua General João Teles"}],
        "N:one": [{"to": "N:two", "distance": 10, "speed_kmh": 36, "street": "Avenida Presidente Vargas"}],
        "N:two": [{"to": "end", "distance": 10, "speed_kmh": 36, "street": "Avenida Presidente Vargas"}],
        "end": [],
    }
    wait_calls = []

    def signal_wait(_world, sid, via, arrival):
        wait_calls.append((sid, via))
        return 30

    monkeypatch.setattr(route_planner, "_signal_wait", signal_wait)

    path, duration = route_planner._shortest(
        world, graph, "start", "end", {"N:one": semaphore, "N:two": semaphore})

    assert [node for node, _edge in path] == ["start", "N:one", "N:two", "end"]
    assert duration == pytest.approx(33)
    assert wait_calls == [("S8", "TRANSVERSAL")]
