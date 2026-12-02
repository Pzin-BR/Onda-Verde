import urllib.error

from ondaverde import road_graph


class _Response:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return b'{"elements":[]}'


def test_overpass_502_falls_back_without_cutting_off_query(monkeypatch):
    road_graph._CACHE.clear()
    monkeypatch.setattr(road_graph.C, "OSM_OVERPASS_URL", "https://primary.example/api/interpreter")
    roads = {"nodes": {}, "segments": []}
    monkeypatch.setattr(road_graph, "_parse_elements", lambda _payload: roads)
    calls = []

    def fake_urlopen(request, timeout):
        calls.append((request.full_url, timeout))
        if len(calls) == 1:
            raise urllib.error.HTTPError(request.full_url, 502, "Bad Gateway", {}, None)
        return _Response()

    monkeypatch.setattr(road_graph.urllib.request, "urlopen", fake_urlopen)

    result = road_graph._load_roads(({"lat": -31.3, "lon": -54.1}, {"lat": -31.31, "lon": -54.09}))

    assert result is roads
    assert calls[0][0] == "https://primary.example/api/interpreter"
    assert calls[1][0] == road_graph._OVERPASS_FALLBACK_URLS[0]
    assert all(timeout >= 30 for _, timeout in calls)
    road_graph._CACHE.clear()
