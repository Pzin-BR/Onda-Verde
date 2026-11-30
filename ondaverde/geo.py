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
        if route.get("trajeto"):
            self.points = []
            self.stops = []
            s = 0.0
            for item in route["trajeto"]:
                s += float(item.get("distancia_anterior_m", 0.0))
                p = {"kind": item["kind"], "id": item["id"], "nome": item["nome"],
                     "lat": item["lat"], "lon": item["lon"], "s": s}
                if item["kind"] == "semaforo":
                    p.update({"via": item["via"], "ordem": len(self.stops)})
                    self.stops.append(p)
                self.points.append(p)
            self.length = s
            return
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

    def append_leg(self, leg):
        """Acrescenta um trecho iniciado no ponto final atual, preservando as posições já percorridas."""
        if not leg.get("trajeto") or not self.route.get("trajeto"):
            raise ValueError("Trecho sem geometria para acrescentar.")
        old = self.route["trajeto"][-1]
        start = leg["trajeto"][0]
        if old["id"] != start["id"]:
            raise ValueError("O novo trecho não começa no ponto atual da rota.")
        for item in leg["trajeto"][1:]:
            self.route["trajeto"].append(item)
            s = self.length + float(item.get("distancia_anterior_m", 0.0))
            point = {"kind": item["kind"], "id": item["id"], "nome": item["nome"],
                     "lat": item["lat"], "lon": item["lon"], "s": s}
            if item["kind"] == "semaforo":
                point.update({"via": item["via"], "ordem": len(self.stops)})
                self.stops.append(point)
                self.route["paradas"].append({"semaforo_id": item["id"], "via": item["via"],
                                              "distancia_anterior_m": item["distancia_anterior_m"],
                                              "nome": item["nome"], "lat": item["lat"], "lon": item["lon"],
                                              "georef": item.get("georef", "FICTICIO")})
            self.points.append(point)
            self.length = s
        self.route["destino"] = leg["destino"]
        self.route["destino_id"] = leg["destino_id"]
        self.route["distancia_total_m"] = round(self.length, 1)
        self.route["distancia_final_m"] = leg["distancia_final_m"]
        self.route["tempo_estimado_s"] = round(self.route.get("tempo_estimado_s", 0) + leg["tempo_estimado_s"], 1)
        self.route["nome"] = f"Base → chamado em {self.route['local_chamado_nome']} → {leg['destino']['nome']}"
        refs = [p.get("georef") for p in self.route["trajeto"]]
        self.route["georef"] = ("REAL" if all(x == "REAL" for x in refs) else
                                "APROXIMADO" if "APROXIMADO" in refs else "FICTICIO")
        self.route["aguardando_destino"] = False

    def replace_remaining_leg(self, leg, current_s, elapsed_s=0.0):
        """Troca o trecho à frente, preservando a geometria e distância já percorridas."""
        if not self.route.get("trajeto") or not leg.get("trajeto"):
            raise ValueError("Trecho sem geometria para recalcular.")
        current_s = min(max(float(current_s), 0.0), self.length)
        _, _, _, segment_idx = self.position_at(current_s)
        keep_count = segment_idx + 1
        while keep_count < len(self.points) and self.points[keep_count]["s"] <= current_s + 1e-6:
            keep_count += 1
        prefix = list(self.route["trajeto"][:keep_count])
        base = self.points[keep_count - 1]
        if current_s > base["s"] + 1e-6:
            start = leg["trajeto"][0]
            prefix.append({**start, "kind": "posicao", "nome": "Posição atual",
                           "distancia_anterior_m": current_s - base["s"], "via": None})
        route = dict(self.route)
        route["trajeto"] = prefix + list(leg["trajeto"][1:])
        route["paradas"] = [{"semaforo_id": item["id"], "via": item["via"],
                             "distancia_anterior_m": item["distancia_anterior_m"],
                             "nome": item["nome"], "lat": item["lat"], "lon": item["lon"],
                             "georef": item.get("georef", "FICTICIO")}
                            for item in route["trajeto"] if item["kind"] == "semaforo"]
        route["destino"] = leg["destino"]
        route["destino_id"] = leg["destino_id"]
        route["distancia_final_m"] = leg["distancia_final_m"]
        route["distancia_total_m"] = round(sum(float(p.get("distancia_anterior_m", 0.0))
                                                  for p in route["trajeto"]), 1)
        route["tempo_estimado_s"] = round(float(elapsed_s) + float(leg["tempo_estimado_s"]), 1)
        route["nome"] = f"Sugestão recalculada: {self.route['origem']['nome']} → {leg['destino']['nome']}"
        refs = [p.get("georef") for p in route["trajeto"]]
        route["georef"] = ("REAL" if refs and all(x == "REAL" for x in refs) else
                           "APROXIMADO" if "APROXIMADO" in refs else "FICTICIO")
        return RouteGeometry(route)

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
