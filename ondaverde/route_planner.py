# -*- coding: utf-8 -*-
"""Montagem de itinerários base → chamado → hospital sobre a rede cadastrada."""
import heapq
import itertools
import math
import re
import unicodedata
import uuid

from .geo import haversine_m
from .phase_engine import AXIS_FROM_NAME, PHASE_ORDER, GREEN_OF
from .road_graph import RoadDataError, build_graph, nearest_road_nodes

class RoutePlanError(Exception):
    def __init__(self, message, code=409):
        super().__init__(message)
        self.code = code


def _duration(x, phase):
    return x.normal_duration(phase)


def _signal_wait(world, sid, via, elapsed):
    """Espera estimada até o verde da via, projetando o ciclo normal até a chegada."""
    x = world.engine.x.get(sid)
    if not x:
        return 0.0
    target = GREEN_OF[AXIS_FROM_NAME[via]]
    now = world.t + elapsed
    phase = x.phase
    phase_end = x._planned_end()
    guard = 0
    while phase_end <= now and guard < len(PHASE_ORDER) * 4:
        phase = PHASE_ORDER[(PHASE_ORDER.index(phase) + 1) % len(PHASE_ORDER)]
        phase_end += _duration(x, phase)
        guard += 1
    if phase == target:
        return 0.0
    wait = max(0.0, phase_end - now)
    i = (PHASE_ORDER.index(phase) + 1) % len(PHASE_ORDER)
    while PHASE_ORDER[i] != target:
        wait += _duration(x, PHASE_ORDER[i])
        i = (i + 1) % len(PHASE_ORDER)
    return wait


def _street_key(name):
    """Normaliza abreviações comuns sem confundir nomes genéricos com uma rua."""
    value = unicodedata.normalize("NFKD", str(name or "").lower())
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = re.sub(r"\b(av|avenida)\b", "avenida", value)
    value = re.sub(r"\b(r|rua)\b", "rua", value)
    value = re.sub(r"\b(gen)\b", "general", value)
    value = re.sub(r"\b(dr)\b", "doutor", value)
    value = re.sub(r"[^a-z0-9]+", " ", value).strip()
    return value


def _signal_axis(semaphore, street):
    """Descobre o eixo de chegada comparando o nome da rua OSM com o cadastro."""
    road = _street_key(street)
    if not road:
        return "PRINCIPAL"
    for axis, field in (("PRINCIPAL", "via_principal"), ("TRANSVERSAL", "via_transversal")):
        name = _street_key(semaphore.get(field))
        if name and (name in road or road in name):
            return axis
    # A geometria do cruzamento foi confirmada, mas o nome OSM pode estar ausente
    # ou abreviado de forma diferente; o cadastro principal é a melhor estimativa.
    return "PRINCIPAL"


def _shortest(world, graph, start, target, signal_nodes, depart_offset=0.0):
    """Dijkstra por tempo: velocidade estimada por classe viária + sinais cruzados."""
    start_state = (start, None)
    best = {start_state: 0.0}
    previous = {}
    serial = itertools.count()
    queue = [(0.0, next(serial), start_state)]
    target_state = None
    while queue:
        elapsed, _, state = heapq.heappop(queue)
        node, active_signal = state
        if elapsed > best.get(state, float("inf")) + 1e-9:
            continue
        if node == target:
            target_state = state
            break
        for edge in graph.get(node, ()):
            travel = edge["distance"] / (edge["speed_kmh"] / 3.6)
            arrival = elapsed + travel
            semaphore = signal_nodes.get(edge["to"])
            signal_id = semaphore["id"] if semaphore else None
            wait = 0.0
            if semaphore and signal_id != active_signal:
                via = _signal_axis(semaphore, edge.get("street", ""))
                wait = _signal_wait(world, semaphore["id"], via, depart_offset + arrival)
            candidate = arrival + wait
            next_state = (edge["to"], signal_id)
            if candidate + 1e-9 < best.get(next_state, float("inf")):
                best[next_state] = candidate
                previous[next_state] = (state, edge)
                heapq.heappush(queue, (candidate, next(serial), next_state))
    if target_state is None:
        raise RoutePlanError("As ruas OpenStreetMap não formam um caminho dirigível entre estes pontos.")
    path = [(target_state[0], None)]
    state = target_state
    while state != start_state:
        state, edge = previous[state]
        path.append((state[0], edge))
    path.reverse()
    return path, best[target_state]


def _build_leg(world, origin, destination, call_id=None, depart_offset=0.0):
    if not origin.get("id") or origin["id"] == destination.get("id"):
        raise RoutePlanError("Origem e destino devem ser diferentes.", 400)
    try:
        graph, coords, anchors = build_graph(origin, destination)
    except RoadDataError as exc:
        raise RoutePlanError(str(exc), 502) from exc
    signals = nearest_road_nodes(coords, world.semaforos)
    path, duration = _shortest(world, graph, anchors["start"], anchors["end"], signals, depart_offset)
    anchor_points = {
        anchors["start"]: {**origin, "kind": "chamado" if origin["id"] == call_id else "local", "via": None},
        anchors["end"]: {**destination, "kind": "chamado" if destination["id"] == call_id else "local", "via": None},
    }

    trajeto, stops, total_m = [], [], 0.0
    previous = None
    previous_signal = None
    for node, edge in path:
        if node in anchor_points:
            point = anchor_points[node]
            previous_signal = None
        else:
            coordinate = coords[node]
            semaphore = signals.get(node)
            if semaphore and semaphore["id"] != previous_signal:
                via = _signal_axis(semaphore, edge.get("street", "") if edge else "")
                point = {"kind": "semaforo", "id": semaphore["id"],
                         "nome": semaphore.get("nome") or semaphore["id"],
                         "lat": coordinate[0], "lon": coordinate[1],
                         "georef": semaphore.get("georef", "FICTICIO"), "via": via}
                previous_signal = semaphore["id"]
            else:
                street = edge.get("street", "") if edge else ""
                point = {"kind": "via", "id": "OSM-" + str(node).split(":", 1)[-1],
                         "nome": street or "Rua sem nome", "lat": coordinate[0], "lon": coordinate[1],
                         "georef": "APROXIMADO", "via": None}
                previous_signal = semaphore["id"] if semaphore else None
        distance = (haversine_m(previous["lat"], previous["lon"], point["lat"], point["lon"])
                    if previous else 0.0)
        point = {**point, "distancia_anterior_m": distance}
        trajeto.append(point)
        total_m += distance
        if point["kind"] == "semaforo":
            stops.append({"semaforo_id": point["id"], "via": point["via"],
                          "distancia_anterior_m": distance, "nome": point["nome"], "lat": point["lat"],
                          "lon": point["lon"], "georef": point["georef"]})
        previous = point
    if len(trajeto) < 2 or total_m < 10:
        raise RoutePlanError("O trajeto calculado é curto demais.")
    return {
        "id": "AUTO-" + uuid.uuid4().hex[:12].upper(), "provedor_rotas": "onda_verde_osm",
        "nome": f"{origin['nome']} → {destination['nome']}",
        "origem_id": origin["id"], "destino_id": destination["id"], "origem": origin, "destino": destination,
        "paradas": stops, "trajeto": trajeto,
        "distancia_final_m": trajeto[-1]["distancia_anterior_m"], "distancia_total_m": round(total_m, 1),
        "tempo_estimado_s": round(duration, 1),
        "georef": ("REAL" if all(p["georef"] == "REAL" for p in trajeto) else
                   "APROXIMADO" if any(p["georef"] == "APROXIMADO" for p in trajeto) else "FICTICIO"),
    }

def plan_to_call(world, call_id):
    locations = {l["id"]: l for l in world.db.list_locais()}
    bases = [l for l in locations.values() if l["tipo"] == "BASE"]
    if len(bases) != 1:
        raise RoutePlanError("Cadastre exatamente uma base de ambulâncias para calcular as rotas.")
    call = locations.get(call_id)
    if not call:
        raise RoutePlanError("Local do chamado não encontrado.", 404)
    if call["tipo"] == "BASE":
        raise RoutePlanError("O local do chamado não pode ser a base das ambulâncias.", 400)
    route = _build_leg(world, bases[0], call, call_id=call_id)
    route.update({"nome": f"Base → chamado em {call['nome']} (aguardando destino)",
                  "local_chamado_id": call_id, "local_chamado_nome": call["nome"],
                  "aguardando_destino": True})
    return route


def plan_to_hospital(world, call_id, hospital_id, depart_offset=0.0):
    locations = {l["id"]: l for l in world.db.list_locais()}
    call, hospital = locations.get(call_id), locations.get(hospital_id)
    if not call:
        raise RoutePlanError("Local do chamado não encontrado.", 404)
    if not hospital or hospital["tipo"] != "HOSPITAL":
        raise RoutePlanError("Escolha uma UPA ou Santa Casa cadastrada como hospital.", 404)
    return _build_leg(world, call, hospital, depart_offset=depart_offset)


def plan_from_current_position(world, codigo, lat, lon, destination_id, georef="FICTICIO", call_id=None):
    locations = {l["id"]: l for l in world.db.list_locais()}
    destination = locations.get(destination_id)
    if not destination:
        raise RoutePlanError("Destino atual não encontrado.", 404)
    origin = {"id": f"POS-{codigo}", "nome": f"Posição atual de {codigo}",
              "lat": float(lat), "lon": float(lon), "georef": georef}
    return _build_leg(world, origin, destination, call_id=call_id, depart_offset=0.0)
