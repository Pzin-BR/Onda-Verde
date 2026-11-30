# -*- coding: utf-8 -*-
"""Montagem de itinerários base → chamado → hospital sobre a rede cadastrada."""
import heapq
import json
import math
import re
import threading
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid

from . import config as C
from .geo import haversine_m
from .phase_engine import AXIS_FROM_NAME, PHASE_ORDER, GREEN_OF

MAX_STREET_GAP_M = 2500.0
LOCAL_SNAP_LIMIT_M = 2500.0
LOCAL_SNAP_COUNT = 3
GENERIC_STREETS = {"", "via principal", "via transversal", "principal", "transversal", "via"}
MAX_ROUTING_SNAP_M = 250.0
ROUTE_SIMPLIFY_M = 2.0
_ROAD_CACHE = {}
_ROAD_CACHE_LOCK = threading.Lock()


def _simplify_geometry(coords):
    """Reduz pontos redundantes sem arredondar curvas relevantes da rua (Ramer–Douglas–Peucker)."""
    if len(coords) <= 2:
        return coords
    lat0 = sum(point[1] for point in coords) / len(coords)
    scale_x = 111320.0 * math.cos(math.radians(lat0))
    scale_y = 110574.0
    xy = [(point[0] * scale_x, point[1] * scale_y) for point in coords]
    keep = {0, len(coords) - 1}
    pending = [(0, len(coords) - 1)]
    while pending:
        start, end = pending.pop()
        ax, ay = xy[start]
        bx, by = xy[end]
        dx, dy = bx - ax, by - ay
        denom = dx * dx + dy * dy
        max_distance, max_index = -1.0, None
        for index in range(start + 1, end):
            px, py = xy[index]
            ratio = 0.0 if denom == 0 else min(1.0, max(0.0, ((px - ax) * dx + (py - ay) * dy) / denom))
            distance = ((px - ax - ratio * dx) ** 2 + (py - ay - ratio * dy) ** 2) ** 0.5
            if distance > max_distance:
                max_distance, max_index = distance, index
        if max_index is not None and max_distance > ROUTE_SIMPLIFY_M:
            keep.add(max_index)
            pending.extend(((start, max_index), (max_index, end)))
    return [coords[index] for index in sorted(keep)]


def _road_legs(anchors):
    """Obtém uma geometria viária por trecho via API compatível com OSRM."""
    if len(anchors) < 2:
        return []
    coords_key = tuple((round(float(p["lon"]), 6), round(float(p["lat"]), 6)) for p in anchors)
    cache_key = (C.ROUTING_BASE_URL, coords_key)
    with _ROAD_CACHE_LOCK:
        cached = _ROAD_CACHE.get(cache_key)
    if cached is not None:
        return cached

    coordinates = ";".join(f"{lon:.6f},{lat:.6f}" for lon, lat in coords_key)
    query = urllib.parse.urlencode({"overview": "full", "geometries": "geojson", "steps": "true"})
    url = f"{C.ROUTING_BASE_URL}/route/v1/driving/{coordinates}?{query}"
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "OndaVerde/1.0 (simulacao de rotas)"})
        with urllib.request.urlopen(request, timeout=C.ROUTING_TIMEOUT_S) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise RoutePlanError("Não foi possível consultar o roteador viário. Verifique a conexão ou configure "
                             "ONDA_VERDE_ROUTING_URL com uma instância OSRM acessível.") from exc

    if payload.get("code") != "Ok" or len(payload.get("routes", [])) != 1:
        raise RoutePlanError("O roteador viário não encontrou caminho entre os pontos deste trecho. "
                             "Confira as coordenadas dos locais e semáforos.")
    waypoints = payload.get("waypoints") or []
    if len(waypoints) != len(anchors) or any(float(w.get("distance", 0)) > MAX_ROUTING_SNAP_M for w in waypoints):
        raise RoutePlanError("Um ponto está longe demais de uma rua dirigível no mapa. Corrija a posição do local "
                             "ou do semáforo antes de sugerir o trajeto.")
    legs = payload["routes"][0].get("legs", [])
    if len(legs) != len(anchors) - 1:
        raise RoutePlanError("O roteador retornou um trajeto incompleto entre os pontos cadastrados.")
    result = []
    for leg in legs:
        coordinates = []
        for step in leg.get("steps", []):
            geometry = step.get("geometry") or {}
            coordinates.extend(geometry.get("coordinates", []))
        cleaned = []
        for point in coordinates:
            if not cleaned or point != cleaned[-1]:
                cleaned.append(point)
        if len(cleaned) < 2:
            raise RoutePlanError("O roteador retornou geometria insuficiente para desenhar a rua.")
        cleaned = _simplify_geometry(cleaned)
        result.append({"coordinates": cleaned, "distance": float(leg.get("distance", 0)),
                       "duration": float(leg.get("duration", 0))})
    with _ROAD_CACHE_LOCK:
        if len(_ROAD_CACHE) >= 512:
            _ROAD_CACHE.pop(next(iter(_ROAD_CACHE)))
        _ROAD_CACHE[cache_key] = result
    return result


class RoutePlanError(Exception):
    def __init__(self, message, code=409):
        super().__init__(message)
        self.code = code


def _local_node(lid):
    return f"L:{lid}"


def _sem_node(sid):
    return f"S:{sid}"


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


def _add_edge(graph, a, b, distance, via=None):
    graph.setdefault(a, []).append({"to": b, "distance": float(distance), "via": via})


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


def _local_connectors(graph, local, semaphores):
    """Liga um endereço aos cruzamentos próximos, sem exigir uma rota pré-cadastrada."""
    origin = _local_node(local["id"])
    graph.setdefault(origin, [])
    nearest = sorted(
        ((node, sem, haversine_m(local["lat"], local["lon"], sem["lat"], sem["lon"]))
         for node, sem in semaphores.items()),
        key=lambda row: row[2],
    )[:LOCAL_SNAP_COUNT]
    for sem_node, sem, distance in nearest:
        if distance > LOCAL_SNAP_LIMIT_M:
            continue
        # O cadastro do local não informa de que lado da interseção ele chega;
        # as duas aproximações ficam como alternativas para o cálculo de tempo.
        for axis in ("PRINCIPAL", "TRANSVERSAL"):
            _add_edge(graph, origin, sem_node, distance, axis)
            _add_edge(graph, sem_node, origin, distance)


def _network(world):
    """Monta uma rede sugerida a partir dos nomes das vias nos semáforos atuais.

    Rotas cadastradas são referências de demonstração/experimento e não determinam o
    itinerário de um atendimento. Cruzamentos que compartilham o nome de uma via são
    ligados aos vizinhos mais próximos ao longo dessa via.
    """
    graph = {}
    semaphores = {_sem_node(s["id"]): s for s in world.semaforos.values()}
    streets = {}
    for node, sem in semaphores.items():
        for axis, field in (("PRINCIPAL", "via_principal"), ("TRANSVERSAL", "via_transversal")):
            key = _street_key(sem.get(field))
            if key and key not in GENERIC_STREETS:
                streets.setdefault(key, []).append((node, axis, sem))

    # Conecta só vizinhos da mesma via informada nos dois cadastros, não cruzamentos
    # arbitrários próximos. O limite evita unir ruas homônimas muito distantes.
    linked = set()
    for key, entries in streets.items():
        unique = {}
        for node, axis, sem in entries:
            unique.setdefault(node, (node, axis, sem))
        rows = list(unique.values())
        for node, axis, sem in rows:
            neighbors = sorted(
                (other for other in rows if other[0] != node),
                key=lambda other: haversine_m(sem["lat"], sem["lon"], other[2]["lat"], other[2]["lon"]),
            )
            for other_node, other_axis, other in neighbors[:2]:
                distance = haversine_m(sem["lat"], sem["lon"], other["lat"], other["lon"])
                if distance > MAX_STREET_GAP_M:
                    continue
                pair = (key, *sorted((node, other_node)))
                if pair in linked:
                    continue
                linked.add(pair)
                _add_edge(graph, node, other_node, distance, other_axis)
                _add_edge(graph, other_node, node, distance, axis)

    locations = {l["id"]: l for l in world.db.list_locais()}
    for local in locations.values():
        _local_connectors(graph, local, semaphores)
    # Semáforos ou endereços sem rede de vias nomeadas ainda permitem uma sugestão
    # direta, explicitamente sem cruzamentos no trecho calculado.
    if not semaphores:
        local_nodes = [_local_node(lid) for lid in locations]
        for i, a in enumerate(local_nodes):
            for b in local_nodes[i + 1:]:
                la, lb = locations[a[2:]], locations[b[2:]]
                d = haversine_m(la["lat"], la["lon"], lb["lat"], lb["lon"])
                _add_edge(graph, a, b, d)
                _add_edge(graph, b, a, d)
    return graph, semaphores, locations


def _shortest(world, graph, start, target, depart_offset=0.0):
    """Dijkstra por tempo estimado: deslocamento a 60 km/h + espera projetada nos sinais."""
    speed = C.DEFAULT_CRUISE_KMH / 3.6
    best = {start: 0.0}
    previous = {}
    queue = [(0.0, start)]
    while queue:
        elapsed, node = heapq.heappop(queue)
        if elapsed > best.get(node, float("inf")) + 1e-9:
            continue
        if node == target:
            break
        for edge in graph.get(node, ()):
            travel = edge["distance"] / speed
            arrival = elapsed + travel
            wait = 0.0
            if edge["to"].startswith("S:") and edge["via"]:
                wait = _signal_wait(world, edge["to"][2:], edge["via"], depart_offset + arrival)
            candidate = arrival + wait
            if candidate + 1e-9 < best.get(edge["to"], float("inf")):
                best[edge["to"]] = candidate
                previous[edge["to"]] = (node, edge)
                heapq.heappush(queue, (candidate, edge["to"]))
    if target not in best:
        raise RoutePlanError("Não encontrei uma sugestão conectada pelas vias informadas nos semáforos próximos. "
                             "Confira os nomes das vias principal e transversal e o posicionamento dos pontos.")
    path = [(target, None)]
    node = target
    while node != start:
        node, edge = previous[node]
        path.append((node, edge))
    path.reverse()
    # Cada ponto leva a aresta que chega nele (distância e via de aproximação).
    normalized = [(path[0][0], None)]
    for i in range(1, len(path)):
        node = path[i][0]
        normalized.append((node, previous[path[i][0]][1]))
    return normalized, best[target]


def _build_leg(world, origin, destination, call_id=None, depart_offset=0.0):
    locations = {l["id"]: l for l in world.db.list_locais()}
    if destination["id"] not in locations or not origin.get("id"):
        raise RoutePlanError("Origem ou destino não encontrado.", 404)
    virtual_origin = origin["id"] not in locations
    graph, semaphores, locations = _network(world)
    start, end = _local_node(origin["id"]), _local_node(destination["id"])
    if virtual_origin:
        locations[origin["id"]] = origin
        _local_connectors(graph, origin, semaphores)
    for node in (start, end):
        graph.setdefault(node, [])
    path, duration = _shortest(world, graph, start, end, depart_offset)

    anchor_points = []
    for node, edge in path:
        if node.startswith("S:"):
            source = semaphores[node]
            kind, ident, name = "semaforo", source["id"], source.get("nome") or source["id"]
            via = edge["via"] if edge else "PRINCIPAL"
        else:
            ident = node[2:]
            source = locations[ident]
            kind = "chamado" if ident == call_id else "local"
            name, via = source["nome"], None
        anchor_points.append({"kind": kind, "id": ident, "nome": name, "lat": source["lat"],
                              "lon": source["lon"], "georef": source.get("georef", "FICTICIO"),
                              "via": via})

    road_legs = _road_legs(anchor_points)
    trajeto, stops, total_m = [], [], 0.0

    def append_point(point, distance):
        nonlocal total_m
        point = {**point, "distancia_anterior_m": distance}
        trajeto.append(point)
        total_m += distance
        if point["kind"] == "semaforo":
            stops.append({"semaforo_id": point["id"], "via": point["via"],
                          "distancia_anterior_m": distance, "nome": point["nome"],
                          "lat": point["lat"], "lon": point["lon"], "georef": point["georef"]})

    append_point(anchor_points[0], 0.0)
    duration = 0.0
    speed = C.DEFAULT_CRUISE_KMH / 3.6
    for i, road in enumerate(road_legs, start=1):
        coords = road["coordinates"]
        raw_distances = [haversine_m(coords[j - 1][1], coords[j - 1][0], coords[j][1], coords[j][0])
                         for j in range(1, len(coords))]
        raw_total = sum(raw_distances)
        scale = road["distance"] / raw_total if raw_total > 0 else 1.0
        for j, (lon, lat) in enumerate(coords):
            if j == 0:
                previous = trajeto[-1]
                distance = haversine_m(previous["lat"], previous["lon"], lat, lon)
            else:
                distance = raw_distances[j - 1] * scale
            append_point({"kind": "via", "id": f"OSM-{i}-{j}", "nome": "Via mapeada",
                          "lat": lat, "lon": lon, "georef": "APROXIMADO", "via": None}, distance)
            duration += distance / speed

        endpoint = anchor_points[i]
        last = trajeto[-1]
        connector = haversine_m(last["lat"], last["lon"], endpoint["lat"], endpoint["lon"])
        append_point(endpoint, connector)
        duration += connector / speed
        if endpoint["kind"] == "semaforo":
            wait = _signal_wait(world, endpoint["id"], endpoint["via"], depart_offset + duration)
            duration += wait
    if (len(trajeto) < 2 or total_m < 10) and origin["id"] != destination["id"]:
        raise RoutePlanError("O trajeto calculado é curto demais ou não possui cruzamentos conectados.")

    route = {
        "id": "AUTO-" + uuid.uuid4().hex[:12].upper(),
        "nome": f"{origin['nome']} → {destination['nome']}",
        "origem_id": origin["id"], "destino_id": destination["id"], "origem": origin, "destino": destination,
        "paradas": stops, "trajeto": trajeto,
        "distancia_final_m": trajeto[-1]["distancia_anterior_m"], "distancia_total_m": round(total_m, 1),
        "tempo_estimado_s": round(duration, 1),
        "georef": ("REAL" if all(p["georef"] == "REAL" for p in trajeto) else
                   "APROXIMADO" if any(p["georef"] == "APROXIMADO" for p in trajeto) else "FICTICIO"),
    }
    return route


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
