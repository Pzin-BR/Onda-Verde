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
MAX_SIGNAL_ROUTE_OFFSET_M = 30.0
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
    """Obtém a geometria recomendada do Google Maps ou do OSRM configurado."""
    if len(anchors) < 2:
        return {"legs": [], "waypoints": []}
    if C.ROUTING_PROVIDER == "google":
        return _google_road_legs(anchors)
    if C.ROUTING_PROVIDER != "osrm":
        raise RoutePlanError("ONDA_VERDE_ROUTING_PROVIDER deve ser 'google' ou 'osrm'.", 500)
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
    if (len(waypoints) != len(anchors)
            or any(float(w.get("distance", 0)) > MAX_ROUTING_SNAP_M
                   or not isinstance(w.get("location"), list)
                   or len(w["location"]) != 2 for w in waypoints)):
        raise RoutePlanError("Um ponto está longe demais de uma rua dirigível no mapa. Corrija a posição do local "
                             "ou do semáforo antes de sugerir o trajeto.")
    legs = payload["routes"][0].get("legs", [])
    if len(legs) != len(anchors) - 1:
        raise RoutePlanError("O roteador retornou um trajeto incompleto entre os pontos cadastrados.")
    result = []
    for leg in legs:
        coordinates = []
        steps = []
        for step in leg.get("steps", []):
            geometry = step.get("geometry") or {}
            step_coordinates = geometry.get("coordinates", [])
            coordinates.extend(step_coordinates)
            if len(step_coordinates) >= 2:
                steps.append({"coordinates": step_coordinates, "name": step.get("name") or ""})
        cleaned = []
        for point in coordinates:
            if not cleaned or point != cleaned[-1]:
                cleaned.append(point)
        if len(cleaned) < 2:
            raise RoutePlanError("O roteador retornou geometria insuficiente para desenhar a rua.")
        cleaned = _simplify_geometry(cleaned)
        result.append({"coordinates": cleaned, "steps": steps, "distance": float(leg.get("distance", 0)),
                       "duration": float(leg.get("duration", 0))})
    result = {"legs": result,
              "waypoints": [{"lon": float(w["location"][0]), "lat": float(w["location"][1])}
                            for w in waypoints]}
    with _ROAD_CACHE_LOCK:
        if len(_ROAD_CACHE) >= 512:
            _ROAD_CACHE.pop(next(iter(_ROAD_CACHE)))
        _ROAD_CACHE[cache_key] = result
    return result


def _decode_google_polyline(encoded):
    points, index, lat, lon = [], 0, 0, 0
    while index < len(encoded):
        values = []
        for _ in range(2):
            result, shift = 0, 0
            while True:
                byte = ord(encoded[index]) - 63
                index += 1
                result |= (byte & 0x1f) << shift
                shift += 5
                if byte < 0x20:
                    break
            values.append(~(result >> 1) if result & 1 else result >> 1)
        lat += values[0]
        lon += values[1]
        points.append([lon / 1e5, lat / 1e5])
    return points


def _google_road_legs(anchors):
    """Usa TRAFFIC_AWARE_OPTIMAL, o perfil documentado como equivalente ao Maps."""
    if not C.GOOGLE_MAPS_ROUTES_API_KEY:
        raise RoutePlanError("Configure GOOGLE_MAPS_ROUTES_API_KEY para usar o roteador Google Maps.", 503)
    origin, destination = anchors[0], anchors[-1]
    payload = {
        "origin": {"location": {"latLng": {"latitude": float(origin["lat"]), "longitude": float(origin["lon"])}}},
        "destination": {"location": {"latLng": {"latitude": float(destination["lat"]), "longitude": float(destination["lon"])}}},
        "travelMode": "DRIVE", "routingPreference": "TRAFFIC_AWARE_OPTIMAL",
        "polylineQuality": "HIGH_QUALITY", "polylineEncoding": "ENCODED_POLYLINE",
        "languageCode": "pt-BR", "units": "METRIC",
    }
    request = urllib.request.Request("https://routes.googleapis.com/directions/v2:computeRoutes",
        data=json.dumps(payload).encode("utf-8"), method="POST", headers={
            "Content-Type": "application/json", "X-Goog-Api-Key": C.GOOGLE_MAPS_ROUTES_API_KEY,
            "X-Goog-FieldMask": ("routes.distanceMeters,routes.duration,routes.polyline.encodedPolyline,"
                "routes.legs.distanceMeters,routes.legs.duration,routes.legs.steps.distanceMeters,"
                "routes.legs.steps.polyline.encodedPolyline,routes.legs.steps.navigationInstruction.instructions"),
            "User-Agent": "OndaVerde/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=C.ROUTING_TIMEOUT_S) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            error = json.loads(exc.read().decode("utf-8")).get("error", {})
        except (ValueError, OSError):
            error = {}
        details = [str(error.get("message", "")).strip()]
        if error.get("status"):
            details.append("status " + str(error["status"]))
        reasons, services = [], []
        for item in error.get("details", []):
            if not isinstance(item, dict):
                continue
            if item.get("reason"):
                reasons.append(str(item["reason"]))
            service = (item.get("metadata") or {}).get("service")
            if service:
                services.append(str(service))
        if reasons:
            details.append("motivo " + ", ".join(dict.fromkeys(reasons)))
        if services:
            details.append("service " + ", ".join(dict.fromkeys(services)))
        detail = "; ".join(part for part in details if part)
        raise RoutePlanError("Google Routes API recusou o cálculo. Confira a chave, o faturamento e se a Routes API "
                             "está habilitada." + (f" Detalhe: {detail}" if detail else ""), 502) from exc
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise RoutePlanError("Não foi possível consultar a Google Routes API.", 502) from exc
    routes = data.get("routes") or []
    if not routes:
        raise RoutePlanError("O Google Maps não encontrou um trajeto dirigível entre estes pontos.")
    route = routes[0]
    legs = route.get("legs") or []
    if len(legs) != 1:
        raise RoutePlanError("O Google Maps retornou um trajeto incompleto.")
    steps, coordinates = [], []
    for step in legs[0].get("steps") or []:
        encoded = (step.get("polyline") or {}).get("encodedPolyline")
        if not encoded:
            continue
        path = _decode_google_polyline(encoded)
        coordinates.extend(path if not coordinates else path[1:])
        steps.append({"coordinates": path,
                      "name": (step.get("navigationInstruction") or {}).get("instructions", "")})
    if len(coordinates) < 2:
        encoded = (route.get("polyline") or {}).get("encodedPolyline")
        coordinates = _decode_google_polyline(encoded) if encoded else []
    if len(coordinates) < 2:
        raise RoutePlanError("O Google Maps não retornou geometria suficiente para desenhar o trajeto.")
    try:
        duration_s = float(str(route.get("duration", "0s")).rstrip("s"))
    except ValueError:
        duration_s = 0.0
    return {"legs": [{"coordinates": coordinates, "steps": steps,
                      "distance": float(route.get("distanceMeters", 0)), "duration": duration_s}],
            "waypoints": []}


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


def _project_onto_segment(lon, lat, a, b):
    """Projeta um ponto [lon, lat] no segmento a-b; retorna t, ponto e afastamento em metros."""
    scale_x = 111320.0 * math.cos(math.radians(lat))
    scale_y = 110574.0
    ax, ay = (a[0] - lon) * scale_x, (a[1] - lat) * scale_y
    bx, by = (b[0] - lon) * scale_x, (b[1] - lat) * scale_y
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    t = 0.0 if denom == 0 else min(1.0, max(0.0, -(ax * dx + ay * dy) / denom))
    x, y = ax + t * dx, ay + t * dy
    return t, (lon + x / scale_x, lat + y / scale_y), math.hypot(x, y)


def _closest_on_geometry(lon, lat, coordinates):
    """Retorna projeção mais próxima no traçado e a distância acumulada até ela."""
    best, distance_before = None, 0.0
    for index, (a, b) in enumerate(zip(coordinates, coordinates[1:])):
        t, point, offset = _project_onto_segment(lon, lat, a, b)
        length = haversine_m(a[1], a[0], b[1], b[0])
        candidate = (offset, distance_before + length * t, index, t, point)
        if best is None or candidate[0] < best[0]:
            best = candidate
        distance_before += length
    return best


def _semaphore_events(road, semaphores):
    """Seleciona só semáforos próximos da geometria viária recomendada."""
    coordinates = road["coordinates"]
    route_length = sum(haversine_m(a[1], a[0], b[1], b[0])
                       for a, b in zip(coordinates, coordinates[1:]))
    events = []
    for sem in semaphores.values():
        projected = _closest_on_geometry(sem["lon"], sem["lat"], coordinates)
        if not projected or projected[0] > MAX_SIGNAL_ROUTE_OFFSET_M:
            continue
        _, along, segment_index, fraction, point = projected
        # Um semáforo no ponto de partida ou destino não é uma passagem futura.
        if along < 5.0 or route_length - along < 5.0:
            continue

        principal = _street_key(sem.get("via_principal"))
        transversal = _street_key(sem.get("via_transversal"))
        nearest_step = None
        for step in road.get("steps", []):
            step_projection = _closest_on_geometry(sem["lon"], sem["lat"], step["coordinates"])
            if step_projection and (nearest_step is None or step_projection[0] < nearest_step[0]):
                nearest_step = (step_projection[0], _street_key(step.get("name")))
        step_name = nearest_step[1] if nearest_step else ""
        on_transversal = bool(transversal and transversal in step_name)
        on_principal = bool(principal and principal in step_name)
        if on_transversal and not on_principal:
            via = "TRANSVERSAL"
        else:
            via = "PRINCIPAL"
        events.append({"semaforo": sem, "segmento": segment_index, "fracao": fraction,
                       "lon": point[0], "lat": point[1], "via": via})
    events.sort(key=lambda event: (event["segmento"], event["fracao"], event["semaforo"]["id"]))
    return events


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
        raise RoutePlanError("Origem ou destino n\u00e3o encontrado.", 404)
    anchor_points = [
        {**origin, "kind": "chamado" if origin["id"] == call_id else "local", "via": None},
        {**destination, "kind": "chamado" if destination["id"] == call_id else "local", "via": None},
    ]
    # Route only between origin and destination. Signals are not waypoints;
    # include them in the simulation only when the chosen path passes nearby.
    road_route = _road_legs(anchor_points)
    if len(road_route["legs"]) != 1:
        raise RoutePlanError("O roteador retornou um trajeto incompleto entre origem e destino.")
    road = road_route["legs"][0]
    events = _semaphore_events(road, world.semaforos)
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
    def travel_duration(distance):
        if road.get("duration") and road.get("distance"):
            return float(distance) * road["duration"] / road["distance"]
        return float(distance) / speed
    coords = road["coordinates"]
    raw_distances = [haversine_m(coords[i - 1][1], coords[i - 1][0], coords[i][1], coords[i][0])
                     for i in range(1, len(coords))]
    raw_total = sum(raw_distances)
    scale = road["distance"] / raw_total if raw_total > 0 else 1.0
    first = coords[0]
    connector = haversine_m(anchor_points[0]["lat"], anchor_points[0]["lon"], first[1], first[0])
    append_point({"kind": "via", "id": "MAP-0", "nome": "Via mapeada", "lat": first[1], "lon": first[0],
                  "georef": "APROXIMADO", "via": None}, connector)
    duration += connector / speed

    events_by_segment = {}
    for event in events:
        events_by_segment.setdefault(event["segmento"], []).append(event)
    for i, (a, b) in enumerate(zip(coords, coords[1:])):
        segment_distance = raw_distances[i] * scale
        covered = 0.0
        for event in events_by_segment.get(i, []):
            fraction = max(covered, min(1.0, event["fracao"]))
            distance = (fraction - covered) * segment_distance
            sem = event["semaforo"]
            append_point({"kind": "semaforo", "id": sem["id"], "nome": sem.get("nome") or sem["id"],
                          "lat": event["lat"], "lon": event["lon"], "georef": sem.get("georef", "FICTICIO"),
                          "via": event["via"]}, distance)
            duration += travel_duration(distance)
            duration += _signal_wait(world, sem["id"], event["via"], depart_offset + duration)
            covered = fraction
        distance = (1.0 - covered) * segment_distance
        append_point({"kind": "via", "id": f"MAP-{i + 1}", "nome": "Via mapeada", "lat": b[1], "lon": b[0],
                      "georef": "APROXIMADO", "via": None}, distance)
        duration += travel_duration(distance)

    endpoint = anchor_points[1]
    last = trajeto[-1]
    connector = haversine_m(last["lat"], last["lon"], endpoint["lat"], endpoint["lon"])
    append_point(endpoint, connector)
    duration += connector / speed
    if (len(trajeto) < 2 or total_m < 10) and origin["id"] != destination["id"]:
        raise RoutePlanError("O trajeto calculado \u00e9 curto demais.")

    return {
        "id": "AUTO-" + uuid.uuid4().hex[:12].upper(), "provedor_rotas": C.ROUTING_PROVIDER,
        "nome": f"{origin['nome']} \u2192 {destination['nome']}",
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
