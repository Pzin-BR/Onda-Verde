# -*- coding: utf-8 -*-
"""
Dados de DEMONSTRAÇÃO (cadastros iniciais). Todos são gravados com demo=1 e aparecem na interface com o
selo "DEMO". São apenas cadastros: nenhum resultado, atendimento ou métrica é criado de antemão.

As coordenadas ficam em Bagé/RS, mas a rede é FICTÍCIA: os cruzamentos e nomes de ruas não correspondem a
cruzamentos reais nem a semáforos reais.
"""
from . import config as C
from .geo import haversine_m

LOCAIS = [
    ("BASE", "Base SAMU Central", "BASE", -31.3300, -54.1210),
    ("HOSP1", "Hospital Regional (demo)", "HOSPITAL", -31.3300, -54.1005),
    ("HOSP2", "Pronto-Socorro Sul (demo)", "HOSPITAL", -31.3325, -54.1030),
    ("OCOR1", "Ocorrência — Bairro Norte", "OCORRENCIA", -31.3270, -54.1090),
]

# id, lat, lon, via principal (L-O), via transversal (N-S), deslocamento do ciclo (s)
SEMAFOROS = [
    ("S1", -31.3300, -54.1180, "Av. Central", "Rua das Palmeiras", 0),
    ("S2", -31.3300, -54.1150, "Av. Central", "Rua do Comércio", 17),
    ("S3", -31.3300, -54.1120, "Av. Central", "Rua Sete de Setembro", 36),
    ("S4", -31.3300, -54.1090, "Av. Central", "Rua da Paz", 8),
    ("S5", -31.3300, -54.1060, "Av. Central", "Rua dos Ipês", 29),
    ("S6", -31.3300, -54.1030, "Av. Central", "Rua Bela Vista", 44),
    ("S7", -31.3325, -54.1180, "Rua Sul", "Rua das Palmeiras", 12),
    ("S8", -31.3325, -54.1120, "Rua Sul", "Rua Sete de Setembro", 31),
    ("S9", -31.3325, -54.1060, "Rua Sul", "Rua dos Ipês", 5),
]

# rota: id, nome, origem, destino, [(semáforo, via de chegada)]
ROTAS = [
    ("ROTA_A", "Corredor Av. Central", "BASE", "HOSP1",
     [("S1", "PRINCIPAL"), ("S2", "PRINCIPAL"), ("S3", "PRINCIPAL"), ("S4", "PRINCIPAL"),
      ("S5", "PRINCIPAL"), ("S6", "PRINCIPAL")]),
    ("ROTA_B", "Via Sul com conversão", "BASE", "HOSP2",
     [("S1", "PRINCIPAL"), ("S7", "TRANSVERSAL"), ("S8", "PRINCIPAL"), ("S9", "PRINCIPAL")]),
    ("ROTA_C", "Bairro Norte → Hospital", "OCOR1", "HOSP1",
     [("S4", "TRANSVERSAL"), ("S5", "PRINCIPAL"), ("S6", "PRINCIPAL")]),
]

AMBULANCIAS = [
    ("AMB-01", "SAMU 01", "IXX-0A01", "USA", "1111"),
    ("AMB-02", "SAMU 02", "IXX-0B02", "USB", "2222"),
    ("AMB-03", "SAMU 03", "IXX-0C03", "USA", "3333"),
]


def _d(a, b):
    return round(haversine_m(a[0], a[1], b[0], b[1]) / 5.0) * 5.0      # arredonda para 5 m


def seed_if_empty(db, demo=None, admin_user=None, admin_password=None):
    """Cria o administrador e os cadastros de demonstração se o banco estiver vazio.

    demo=True (ambiente local): se nenhuma senha foi definida, cria o administrador de DEMONSTRAÇÃO e as ambulâncias de
    demonstração. demo=False (produção): exige ONDA_VERDE_ADMIN_PASSWORD (mín. 10 caracteres) e não cria ambulâncias."""
    demo = C.DEMO_MODE if demo is None else demo
    admin_user = admin_user or C.ADMIN_USER
    pw = admin_password if admin_password is not None else C.ADMIN_PASSWORD
    if db.count_users() == 0:
        if pw is None and demo:
            pw = C.DEMO_ADMIN_PASSWORD
        if not pw:
            raise RuntimeError("Modo produção: defina ONDA_VERDE_ADMIN_PASSWORD (mínimo %d caracteres) para criar o "
                               "administrador na primeira execução." % C.MIN_PASSWORD_LEN)
        if not demo and len(pw) < C.MIN_PASSWORD_LEN:
            raise RuntimeError("ONDA_VERDE_ADMIN_PASSWORD deve ter pelo menos %d caracteres." % C.MIN_PASSWORD_LEN)
        db.create_user(admin_user, pw, "Administrador", "ADMIN")
    if db.query_one("SELECT COUNT(*) AS n FROM semaforos")["n"] == 0 and db.query_one("SELECT COUNT(*) AS n FROM locais")["n"] == 0:
        for lid, nome, tipo, lat, lon in LOCAIS:
            db.save_local(lid, nome, tipo, lat, lon, demo=1)
        for sid, lat, lon, vp, vt, off in SEMAFOROS:
            db.save_semaforo({"id": sid, "nome": sid, "lat": lat, "lon": lon, "via_principal": vp, "via_transversal": vt,
                              "verde_principal_s": 25, "verde_transversal_s": 18, "amarelo_s": 3, "entrelinha_s": 2,
                              "verde_minimo_s": 8, "retencao_max_s": 45, "deslocamento_s": off, "demo": 1})
        loc = {l[0]: (l[3], l[4]) for l in LOCAIS}
        sem = {s[0]: (s[1], s[2]) for s in SEMAFOROS}
        for rid, nome, o, d, stops in ROTAS:
            prev, paradas = loc[o], []
            for sid, via in stops:
                paradas.append({"semaforo_id": sid, "via": via, "distancia_anterior_m": _d(prev, sem[sid])})
                prev = sem[sid]
            db.save_rota(rid, nome, o, d, _d(prev, loc[d]), paradas, demo=1)
    if demo and db.query_one("SELECT COUNT(*) AS n FROM ambulancias")["n"] == 0:
        for codigo, nome, placa, tipo, pin in AMBULANCIAS:
            db.create_ambulancia(codigo, nome, placa, tipo, pin, demo=1)
