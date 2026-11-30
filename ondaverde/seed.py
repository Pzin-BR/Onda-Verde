# -*- coding: utf-8 -*-
"""
Dados de DEMONSTRAÇÃO (cadastros iniciais). Todos são gravados com demo=1 e aparecem na interface com o
selo "DEMO". São apenas cadastros: nenhum resultado, atendimento ou métrica é criado de antemão.

Os cruzamentos abaixo correspondem a locais semaforizados divulgados para Bagé/RS. As coordenadas são aproximações
de referências públicas próximas; não são levantamento municipal nem posições conferidas em campo.
"""
from . import config as C
from .geo import haversine_m

LOCAIS = [
    ("BASE", "Base SAMU Central", "BASE", -31.3300, -54.1210),
    ("HOSP1", "UPA", "HOSPITAL", -31.3300, -54.1005),
    ("HOSP2", "Santa Casa de Caridade", "HOSPITAL", -31.3325, -54.1030),
    ("OCOR1", "Ocorrência — Bairro Norte", "OCORRENCIA", -31.3270, -54.1090),
]

# id, nome do cruzamento, lat/lon aproximados, vias principal/transversal, deslocamento do ciclo (s)
# Cruzamentos divulgados pela Prefeitura e pela imprensa local:
# https://www.bage.rs.gov.br/noticias/municipio-comprara-seis-semaforos-de-ultima-geracao-para-area-central
# https://www.bage.rs.gov.br/noticias/ssm-finaliza-instalacao-de-semaforos-e-sinalizacao-em-tres-novos-pontos
# https://www.jornalminuano.com.br/noticia/2024/08/30/esquina-da-salgado-filho-com-osorio-passa-a-contar-com-semaforo
SEMAFOROS = [
    ("S1", "Av. Sete de Setembro x Rua General Neto", -31.3306, -54.1053, "Av. Sete de Setembro", "Rua General Neto", 0),
    ("S2", "Av. Sete de Setembro x Rua Ismael Soares", -31.3294, -54.1044, "Av. Sete de Setembro", "Rua Ismael Soares", 17),
    ("S3", "Av. Sete de Setembro x Rua Félix da Cunha", -31.3282, -54.1035, "Av. Sete de Setembro", "Rua Félix da Cunha", 36),
    ("S4", "Av. Marechal Floriano x Av. General Neto", -31.3298, -54.1035, "Av. Marechal Floriano", "Av. General Neto", 8),
    ("S5", "Av. General Osório x Av. Juvêncio Lemos", -31.3312, -54.1071, "Av. General Osório", "Av. Juvêncio Lemos", 29),
    ("S6", "Av. General Osório x Rua José Otávio", -31.3294, -54.1073, "Av. General Osório", "Rua José Otávio", 44),
    ("S7", "Av. General Osório x Rua Alan Kardec", -31.3225, -54.1090, "Av. General Osório", "Rua Alan Kardec", 12),
    ("S8", "Av. Marechal Floriano x Rua Venâncio Aires", -31.3173, -54.1055, "Av. Marechal Floriano", "Rua Venâncio Aires", 31),
    ("S9", "Av. Marechal Floriano x Rua Tenente Pedro Fagundes de Oliveira", -31.3190, -54.1060,
     "Av. Marechal Floriano", "Rua Tenente Pedro Fagundes de Oliveira", 5),
]

# rota: id, nome, origem, destino, [(semáforo, via de chegada)]
ROTAS = [
    ("ROTA_A", "Corredor central — Sete de Setembro", "BASE", "HOSP1",
     [("S1", "PRINCIPAL"), ("S2", "PRINCIPAL"), ("S3", "PRINCIPAL"), ("S4", "TRANSVERSAL")]),
    ("ROTA_B", "Corredor central — General Osório", "BASE", "HOSP2",
     [("S7", "PRINCIPAL"), ("S5", "PRINCIPAL"), ("S6", "PRINCIPAL")]),
    ("ROTA_C", "Ligação norte — Marechal Floriano", "OCOR1", "HOSP1",
     [("S8", "TRANSVERSAL"), ("S9", "PRINCIPAL"), ("S3", "TRANSVERSAL")]),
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
        for sid, nome, lat, lon, vp, vt, off in SEMAFOROS:
            db.save_semaforo({"id": sid, "nome": nome, "lat": lat, "lon": lon, "via_principal": vp, "via_transversal": vt,
                              "verde_principal_s": 25, "verde_transversal_s": 18, "amarelo_s": 3, "entrelinha_s": 2,
                              "verde_minimo_s": 8, "retencao_max_s": 45, "deslocamento_s": off,
                              "georef": "APROXIMADO", "demo": 1})
        loc = {l[0]: (l[3], l[4]) for l in LOCAIS}
        sem = {s[0]: (s[2], s[3]) for s in SEMAFOROS}
        for rid, nome, o, d, stops in ROTAS:
            prev, paradas = loc[o], []
            for sid, via in stops:
                paradas.append({"semaforo_id": sid, "via": via, "distancia_anterior_m": _d(prev, sem[sid])})
                prev = sem[sid]
            db.save_rota(rid, nome, o, d, _d(prev, loc[d]), paradas, demo=1)
    if demo:
        # Atualiza apenas os nove pontos do seed antigo (IDs S1-S9 e nome ainda igual ao ID).
        # Cadastros demo que um administrador já personalizou ficam intactos.
        seeded_ids = {s[0] for s in SEMAFOROS}
        for sid, nome, lat, lon, vp, vt, off in SEMAFOROS:
            row = db.get_semaforo(sid)
            if row and row.get("demo") and row["nome"] == sid:
                db.save_semaforo({**row, "nome": nome, "lat": lat, "lon": lon,
                                  "via_principal": vp, "via_transversal": vt,
                                  "georef": "APROXIMADO"}, create=False)
        # Recalcula distâncias das rotas originais de demonstração após mover os pontos.
        loc = {l["id"]: l for l in db.list_locais()}
        sem = {s["id"]: (s["lat"], s["lon"]) for s in db.list_semaforos() if s["id"] in seeded_ids}
        for rid, nome, origem, destino, stops in ROTAS:
            route = db.get_rota(rid)
            if not route or not route.get("demo") or route["nome"] not in ("Corredor Av. Central", "Via Sul com conversão", "Bairro Norte → Hospital"):
                continue
            prev, paradas = (loc[origem]["lat"], loc[origem]["lon"]), []
            for sid, via in stops:
                paradas.append({"semaforo_id": sid, "via": via, "distancia_anterior_m": _d(prev, sem[sid])})
                prev = sem[sid]
            db.save_rota(rid, nome, origem, destino, _d(prev, (loc[destino]["lat"], loc[destino]["lon"])), paradas,
                         demo=1, create=False)
        # Atualiza os locais demonstrativos já existentes em bancos da versão anterior.
        for lid, old_name, name in (("HOSP1", "Hospital Regional (demo)", "UPA"),
                                    ("HOSP2", "Pronto-Socorro Sul (demo)", "Santa Casa de Caridade")):
            row = db.get_local(lid)
            if row and row.get("demo") and row["nome"] == old_name:
                db.execute("UPDATE locais SET nome=? WHERE id=?", (name, lid))
    if demo and db.query_one("SELECT COUNT(*) AS n FROM ambulancias")["n"] == 0:
        for codigo, nome, placa, tipo, pin in AMBULANCIAS:
            db.create_ambulancia(codigo, nome, placa, tipo, pin, demo=1)
