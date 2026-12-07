# -*- coding: utf-8 -*-
"""
Dados de DEMONSTRAÇÃO (cadastros iniciais). Todos são gravados com demo=1 e aparecem na interface com o
selo "DEMO". São apenas cadastros: nenhum resultado, atendimento ou métrica é criado de antemão.

Os cruzamentos abaixo têm coordenadas aproximadas baseadas em referências públicas; não são levantamento preciso.
"""
from . import config as C
from .geo import haversine_m

LOCAIS = [
    ("BASE", "Base SAMU Central", "BASE", -31.32433317834516, -54.09334301197488),
    ("HOSP1", "UPA", "HOSPITAL", -31.321980295664147, -54.09102479973798),
    ("HOSP2", "Santa Casa de Caridade", "HOSPITAL", -31.326269016457818, -54.11086443093222),
    ("OCOR1", "Ocorrência — Bairro Norte", "OCORRENCIA", -31.3270, -54.1090),
]

# id, nome do cruzamento, latitude/longitude, vias principal/transversal, deslocamento do ciclo (s)
# Cruzamentos divulgados pela Prefeitura e pela imprensa local:
# https://www.bage.rs.gov.br/noticias/municipio-comprara-seis-semaforos-de-ultima-geracao-para-area-central
# https://www.bage.rs.gov.br/noticias/ssm-finaliza-instalacao-de-semaforos-e-sinalizacao-em-tres-novos-pontos
# https://www.jornalminuano.com.br/noticia/2024/08/30/esquina-da-salgado-filho-com-osorio-passa-a-contar-com-semaforo
SEMAFOROS = [
    ("S1", "Av. Sete de Setembro x R. Gen. Neto", -31.330770, -54.105552, "Av. Sete de Setembro", "R. Gen. Neto", 0),
    ("S2", "Av. Sete de Setembro x R. Ismael Soares", -31.327801, -54.106008, "Av. Sete de Setembro", "R. Ismael Soares", 17),
    ("S3", "Av. Sete de Setembro x R. Félix da Cunha", -31.333101, -54.105217, "Av. Sete de Setembro", "R. Félix da Cunha", 36),
    ("S4", "R. Gen. Neto x Av. Gen Osório", -31.330958, -54.106929, "R. Gen. Neto", "Av. Gen. Osório", 8),
    ("S5", "R. Gen. Neto x Av. Mal. Floriano", -31.330654, -54.104365, "R. Gen. Neto", "Av. Mal. Floriano", 29),
    ("S6", "R. Gen. Neto x R. Gen. João Téles", -31.330339, -54.101101, "R. Gen. Neto", "R. Gen. João Téles", 29),
    ("S7", "R. Félix da Cunha x R. Barão do Triunfo", -31.325286, -54.109386, "R. Félix da Cunha", "R. Barão do Triunfo", 44),
    ("S8", "Av. Presidente Vargas x R. Gen. João Téles", -31.3245054, -54.1020269, "Av. Presidente Vargas", "R. Gen. João Téles", 12),
    ("S9", "Av. Av. Presidente Vargas x R. Marechal Floriano", -31.324864, -54.105219, "Av. Presidente Vargas", "R. Marechal Floriano", 31),
    ("S10", "Av. Tupi Silveira x Av. Presidente Vargas", -31.325013, -54.106482, "Av. Tupi Silveira", "Av. Presidente Vargas", 5),
]

# Coordenadas da versão de demonstração anterior. Só são usadas para migrar
# registros seed que ainda não foram personalizados no cadastro da aplicação.
LEGACY_SEMAFORO_COORDS = {
    "S1": (-31.3306, -54.1053), "S2": (-31.3294, -54.1044),
    "S3": (-31.3282, -54.1035), "S4": (-31.3298, -54.1035),
    "S5": (-31.3312, -54.1071), "S6": (-31.3294, -54.1073),
    "S7": (-31.3225, -54.1090), "S8": (-31.3173, -54.1055),
    "S9": (-31.3190, -54.1060),
}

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
        # Atualiza somente coordenadas legadas ainda intactas; posições editadas
        # pelo administrador são preservadas. S10 é inserido em bancos seed antigos.
        seeded_ids = {s[0] for s in SEMAFOROS}
        for sid, nome, lat, lon, vp, vt, off in SEMAFOROS:
            row = db.get_semaforo(sid)
            legacy = LEGACY_SEMAFORO_COORDS.get(sid)
            ainda_legado = bool(row and legacy and abs(row["lat"] - legacy[0]) < 1e-7
                                and abs(row["lon"] - legacy[1]) < 1e-7)
            if row and row.get("demo") and ainda_legado:
                db.save_semaforo({**row, "nome": nome, "lat": lat, "lon": lon,
                                  "via_principal": vp, "via_transversal": vt,
                                  "georef": "APROXIMADO"}, create=False)
            elif row is None and db.query_one("SELECT 1 FROM semaforos WHERE demo = 1 LIMIT 1"):
                db.save_semaforo({"id": sid, "nome": nome, "lat": lat, "lon": lon,
                                  "via_principal": vp, "via_transversal": vt,
                                  "verde_principal_s": 25, "verde_transversal_s": 18,
                                  "amarelo_s": 3, "entrelinha_s": 2, "verde_minimo_s": 8,
                                  "retencao_max_s": 45, "deslocamento_s": off,
                                  "georef": "APROXIMADO", "demo": 1})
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
