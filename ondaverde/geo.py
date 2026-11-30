# -*- coding: utf-8 -*-
"""Geometria de rotas: distâncias configuradas, posição no mapa, trechos percorrido/restante."""
import math


def haversine_m(lat1, lon1, lat2, lon2):
    R = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


def bearing_deg(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


class RouteGeometry:
    """Rota = origem -> cruzamentos (em ordem) -> destino.

    As distâncias entre pontos são as CONFIGURADAS pelo administrador (a rua pode curvar);
    a posição no mapa é interpolada pela fração percorrida em cada trecho.
    """

    def __init__(self, route):
        self.route = route
        o = route["origem"]
        self.points = [{"kind": "origem", "id": o["id"], "nome": o["nome"], "lat": o["lat"], "lon": o["lon"], "s": 0.0}]
        s = 0.0
        self.stops = []
        for i, st in enumerate(route["paradas"]):
            s += float(st["distancia_anterior_m"])
            p = {"kind": "semaforo", "id": st["semaforo_id"], "nome": st.get("nome") or st["semaforo_id"],
                 "lat": st["lat"], "lon": st["lon"], "s": s, "via": st["via"], "ordem": i}
            self.points.append(p)
            self.stops.append(p)
        s += float(route.get("distancia_final_m") or 0.0)
        d = route["destino"]
        self.points.append({"kind": "destino", "id": d["id"], "nome": d["nome"], "lat": d["lat"], "lon": d["lon"], "s": s})
        self.length = s

    def position_at(self, s):
        s = min(max(s, 0.0), self.length)
        pts = self.points
        for i in range(len(pts) - 1):
            a, b = pts[i], pts[i + 1]
            if s <= b["s"] or i == len(pts) - 2:
                seg = b["s"] - a["s"]
                f = 0.0 if seg <= 0 else min(1.0, (s - a["s"]) / seg)
                lat = a["lat"] + (b["lat"] - a["lat"]) * f
                lon = a["lon"] + (b["lon"] - a["lon"]) * f
                return lat, lon, bearing_deg(a["lat"], a["lon"], b["lat"], b["lon"]), i
        return pts[-1]["lat"], pts[-1]["lon"], 0.0, len(pts) - 2

    def split(self, s):
        """(trecho percorrido, trecho restante) como listas [lat, lon]."""
        lat, lon, _, idx = self.position_at(s)
        done = [[p["lat"], p["lon"]] for p in self.points[:idx + 1]] + [[lat, lon]]
        rest = [[lat, lon]] + [[p["lat"], p["lon"]] for p in self.points[idx + 1:]]
        return done, rest


def eta_kinematic(d, v, v_target, accel):
    """Tempo (s) para percorrer d metros partindo de v, acelerando até v_target (depois constante).
    Se v > v_target assume que a velocidade cai imediatamente para v_target (conservador)."""
    if d <= 0:
        return 0.0
    vt = max(v_target, 0.1)
    if v >= vt:
        return d / vt
    d_acc = (vt * vt - v * v) / (2 * accel)
    if d <= d_acc:
        return (-v + math.sqrt(v * v + 2 * accel * d)) / accel
    return (vt - v) / accel + (d - d_acc) / vt
