# -*- coding: utf-8 -*-
"""Rede viária OpenStreetMap e conexões de origem/destino para o roteador local."""
import json
import math
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict

from . import config as C
from .geo import haversine_m

ROAD_CLASSES = (
    "motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link",
    "secondary", "secondary_link", "tertiary", "tertiary_link", "unclassified",
    "residential", "living_street", "service", "road",
)
DEFAULT_SPEED_KMH = {
    "motorway": 80, "motorway_link": 45, "trunk": 70, "trunk_link": 40,
    "primary": 50, "primary_link": 35, "secondary": 45, "secondary_link": 30,
    "tertiary": 40, "tertiary_link": 25, "unclassified": 30,
    "residential": 30, "living_street": 15, "service": 15, "road": 25,
}
MAX_SNAP_M = 50.0
_SIGNAL_NODE_CLUSTER_M = 8.0
_CACHE_TTL_S = 24 * 60 * 60
_CACHE_MAX = 24
_CACHE = OrderedDict()
_CACHE_LOCK = threading.Lock()
_OVERPASS_FALLBACK_URLS = (
    "https://ovp.dresel.systems/api-sa/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
)


class RoadDataError(Exception):
    """A rede de ruas não pôde ser obtida ou não cobre os pontos solicitados."""


def _bounds(points):
    lats = [float(point["lat"]) for point in points]
    lons = [float(point["lon"]) for point in points]
    # Snap the request to stable cells so nearby calls reuse the same OSM extract.
    south = math.floor((min(lats) - 0.012) / 0.02) * 0.02
    north = math.ceil((max(lats) + 0.012) / 0.02) * 0.02
    west = math.floor((min(lons) - 0.016) / 0.025) * 0.025
    east = math.ceil((max(lons) + 0.016) / 0.025) * 0.025
    if north - south > 0.14 or east - west > 0.18:
        raise RoadDataError("Os pontos estão distantes demais para montar uma rede viária em uma única consulta.")
    return tuple(round(value, 5) for value in (south, west, north, east))


def _speed(tags, highway):
    raw = str(tags.get("maxspeed", ""))
    match = re.match(r"\s*(\d+(?:[.,]\d+)?)", raw)
    if match:
        value = float(match.group(1).replace(",", "."))
        if "mph" in raw.lower():
            value *= 1.609344
        return max(8.0, min(C.MAX_CRUISE_KMH, value))
    return float(min(C.MAX_CRUISE_KMH, DEFAULT_SPEED_KMH.get(highway, 25)))


def _parse_elements(payload):
    nodes = {}
    ways = []
    for item in payload.get("elements", []):
        if item.get("type") == "node" and "lat" in item and "lon" in item:
            nodes[int(item["id"])] = (float(item["lat"]), float(item["lon"]))
        elif item.get("type") == "way":
            ways.append(item)

    segments = []
    for way in ways:
        tags = way.get("tags") or {}
        highway = tags.get("highway")
        if highway not in ROAD_CLASSES or tags.get("area") == "yes":
            continue
        if any(tags.get(key) in {"no", "private"} for key in ("access", "vehicle", "motor_vehicle")):
            continue
        refs = way.get("nodes") or []
        oneway = str(tags.get("oneway", "")).lower()
        if oneway in {"-1", "reverse"}:
            forward, backward = False, True
        elif oneway in {"yes", "true", "1"} or tags.get("junction") == "roundabout":
            forward, backward = True, False
        else:
            forward, backward = True, True
        street = tags.get("name") or tags.get("ref") or highway.replace("_", " ")
        speed = _speed(tags, highway)
        for index, (a, b) in enumerate(zip(refs, refs[1:])):
            a, b = int(a), int(b)
            if a not in nodes or b not in nodes or a == b:
                continue
            distance = haversine_m(nodes[a][0], nodes[a][1], nodes[b][0], nodes[b][1])
            if distance < 0.1:
                continue
            segments.append({"id": f"{way['id']}:{index}", "a": a, "b": b,
                             "distance": distance, "forward": forward, "backward": backward,
                             "speed_kmh": speed, "street": str(street)})
    if not segments:
        raise RoadDataError("O OpenStreetMap não retornou ruas dirigíveis para esta região.")
    used = {segment["a"] for segment in segments} | {segment["b"] for segment in segments}
    return {"nodes": {node_id: nodes[node_id] for node_id in used}, "segments": segments}


def _load_roads(points):
    bounds = _bounds(points)
    key = bounds
    now = time.monotonic()
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
        if cached and now - cached[0] < _CACHE_TTL_S:
            _CACHE.move_to_end(key)
            return cached[1]

        south, west, north, east = bounds
        classes = "|".join(ROAD_CLASSES)
        query = (f'[out:json][timeout:25];way["highway"~"^({classes})$"]'
                 f"({south:.5f},{west:.5f},{north:.5f},{east:.5f});out body;>;out skel qt;")
        urls = list(dict.fromkeys((C.OSM_OVERPASS_URL, *_OVERPASS_FALLBACK_URLS)))
        failures = []
        roads = None
        # The HTTP read timeout must outlive Overpass's own 25-second query limit,
        # with a small margin to transfer the response.
        request_timeout = max(30.0, float(C.OSM_TIMEOUT_S) + 5.0)
        for url in urls:
            request = urllib.request.Request(
                url, data=urllib.parse.urlencode({"data": query}).encode("ascii"), method="POST",
                headers={"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                         "User-Agent": "OndaVerde/1.0 (roteamento local sobre dados OSM)"},
            )
            try:
                with urllib.request.urlopen(request, timeout=request_timeout) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                if payload.get("remark"):
                    raise RoadDataError("Overpass: " + str(payload["remark"])[:180])
                roads = _parse_elements(payload)
                break
            except urllib.error.HTTPError as exc:
                failures.append(f"{_endpoint_name(url)} respondeu HTTP {exc.code}")
            except RoadDataError as exc:
                failures.append(f"{_endpoint_name(url)}: {exc}")
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
                reason = getattr(exc, "reason", exc)
                failures.append(f"{_endpoint_name(url)}: {str(reason)[:120]}")

        if roads is None:
            if cached:
                return cached[1]
            detail = "; ".join(failures)
            raise RoadDataError(
                "Não consegui obter os dados de ruas do OpenStreetMap. "
                "Verifique a conexão do servidor e tente novamente. " + detail
            )

        _CACHE[key] = (now, roads)
        _CACHE.move_to_end(key)
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)
        return roads


def _endpoint_name(url):
    try:
        return urllib.parse.urlparse(url).hostname or "Overpass"
    except ValueError:
        return "Overpass"


def _project(point, a, b):
    lat, lon = point
    scale_x = 111320.0 * math.cos(math.radians(lat))
    scale_y = 110574.0
    ax, ay = (a[1] - lon) * scale_x, (a[0] - lat) * scale_y
    bx, by = (b[1] - lon) * scale_x, (b[0] - lat) * scale_y
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    fraction = 0.0 if denom == 0 else min(1.0, max(0.0, -(ax * dx + ay * dy) / denom))
    x, y = ax + fraction * dx, ay + fraction * dy
    projected = (lat + y / scale_y, lon + x / scale_x)
    return fraction, projected, math.hypot(x, y)


def _snap(point, roads):
    best = None
    nodes, segments = roads["nodes"], roads["segments"]
    for segment in segments:
        fraction, projected, offset = _project(point, nodes[segment["a"]], nodes[segment["b"]])
        if best is None or offset < best[0]:
            best = (offset, segment, fraction, projected)
    if best is None or best[0] > MAX_SNAP_M:
        distance = round(best[0]) if best else None
        raise RoadDataError(f"O ponto está a {distance or 'mais de ' + str(MAX_SNAP_M)} m de uma rua cadastrada no OpenStreetMap. Ajuste a coordenada para perto da via.")
    return best


def build_graph(origin, destination):
    """Baixa/reusa ruas OSM e cria o grafo dirigido com origens encaixadas nas vias."""
    roads = _load_roads((origin, destination))
    snaps = {"start": _snap((float(origin["lat"]), float(origin["lon"])), roads),
             "end": _snap((float(destination["lat"]), float(destination["lon"])), roads)}
    grouped = {}
    for label, snap in snaps.items():
        _, segment, fraction, projected = snap
        endpoint = segment["a"] if fraction <= 1e-7 else segment["b"] if fraction >= 1 - 1e-7 else None
        node = f"N:{endpoint}" if endpoint is not None else f"P:{label}"
        coord = roads["nodes"][endpoint] if endpoint is not None else projected
        if endpoint is None:
            grouped.setdefault(segment["id"], []).append((fraction, node, coord))
        snaps[label] = {"node": node, "coord": coord, "offset": snap[0], "segment": segment}

    graph = {}
    coords = {f"N:{node_id}": coord for node_id, coord in roads["nodes"].items()}
    for _, rows in grouped.items():
        for _, node, coord in rows:
            coords[node] = coord

    split_ids = set(grouped)
    for segment in roads["segments"]:
        a, b = f"N:{segment['a']}", f"N:{segment['b']}"
        chain = [(0.0, a, coords[a]), (1.0, b, coords[b])]
        if segment["id"] in split_ids:
            chain.extend(grouped[segment["id"]])
            chain.sort(key=lambda row: row[0])
        for left, right in zip(chain, chain[1:]):
            fraction = right[0] - left[0]
            if fraction < 0:
                continue
            edge = {"distance": segment["distance"] * fraction, "speed_kmh": segment["speed_kmh"],
                    "street": segment["street"], "via": None}
            if segment["forward"]:
                _add_graph_edge(graph, left[1], right[1], edge)
            if segment["backward"]:
                _add_graph_edge(graph, right[1], left[1], edge)

    anchors = {}
    for label, point in (("start", origin), ("end", destination)):
        snap = snaps[label]
        anchor = f"L:{point['id']}:{label}"
        coords[anchor] = (float(point["lat"]), float(point["lon"]))
        coords.setdefault(snap["node"], snap["coord"])
        connector = {"distance": snap["offset"], "speed_kmh": 10.0, "street": "acesso à rua", "via": None}
        _add_graph_edge(graph, anchor, snap["node"], connector)
        _add_graph_edge(graph, snap["node"], anchor, connector)
        anchors[label] = anchor

    return graph, coords, anchors


def _add_graph_edge(graph, origin, destination, data):
    graph.setdefault(origin, []).append({"to": destination, **data})
    graph.setdefault(destination, [])


def nearest_road_nodes(coords, semaphores, max_distance_m=45.0):
    """Associa semáforos a nós OSM próximos, incluindo nós de pistas da mesma interseção."""
    road_nodes = [(node, point) for node, point in coords.items() if node.startswith("N:")]
    matches = {}
    for sem in semaphores.values():
        candidates = [(haversine_m(sem["lat"], sem["lon"], point[0], point[1]), node)
                      for node, point in road_nodes]
        distance, node = min(candidates, default=(float("inf"), None))
        if node and distance <= max_distance_m:
            for candidate_distance, candidate_node in candidates:
                if candidate_distance <= min(distance + _SIGNAL_NODE_CLUSTER_M, max_distance_m):
                    matches[candidate_node] = sem
    return matches
