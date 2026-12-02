# -*- coding: utf-8 -*-
"""
Banco de dados SQLite (arquivo único, sem servidor). Persiste entre reinicializações.

Tabelas:
  usuarios, ambulancias, locais, semaforos, rotas, rota_semaforos      (cadastros)
  atendimentos, telemetria, etas, passagens, mudancas_fase, eventos      (histórico)
  experimentos                                                           (comparação COM x SEM)

Dados de DEMONSTRAÇÃO (cadastros iniciais) têm demo=1. Dados de SIMULAÇÃO são os atendimentos
(origem_dado = SIMULACAO para execução ao vivo ou EXPERIMENTO para a bateria COM x SEM).
Nenhum resultado é gravado de antemão: o histórico começa vazio.
"""
import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager

from werkzeug.security import check_password_hash, generate_password_hash

SCHEMA_VERSION = 4

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (chave TEXT PRIMARY KEY, valor TEXT);
CREATE TABLE IF NOT EXISTS usuarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT, usuario TEXT UNIQUE NOT NULL, nome TEXT,
    senha_hash TEXT NOT NULL, papel TEXT NOT NULL DEFAULT 'ADMIN', ativo INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS ambulancias (
    id INTEGER PRIMARY KEY AUTOINCREMENT, codigo TEXT UNIQUE NOT NULL, nome TEXT, placa TEXT,
    tipo TEXT DEFAULT 'USA', pin_hash TEXT NOT NULL, ativo INTEGER DEFAULT 1, demo INTEGER DEFAULT 0,
    criado_em TEXT);
CREATE TABLE IF NOT EXISTS locais (
    id TEXT PRIMARY KEY, nome TEXT NOT NULL, tipo TEXT DEFAULT 'PONTO', lat REAL NOT NULL, lon REAL NOT NULL,
    demo INTEGER DEFAULT 0, georef TEXT DEFAULT 'FICTICIO');
CREATE TABLE IF NOT EXISTS semaforos (
    id TEXT PRIMARY KEY, nome TEXT, lat REAL NOT NULL, lon REAL NOT NULL,
    via_principal TEXT DEFAULT 'Via principal', via_transversal TEXT DEFAULT 'Via transversal',
    verde_principal_s REAL DEFAULT 25, verde_transversal_s REAL DEFAULT 18, amarelo_s REAL DEFAULT 3,
    entrelinha_s REAL DEFAULT 2, verde_minimo_s REAL DEFAULT 8, retencao_max_s REAL DEFAULT 45,
    deslocamento_s REAL DEFAULT 0, ativo INTEGER DEFAULT 1, demo INTEGER DEFAULT 0, georef TEXT DEFAULT 'FICTICIO');
CREATE TABLE IF NOT EXISTS rotas (
    id TEXT PRIMARY KEY, nome TEXT NOT NULL, origem_id TEXT NOT NULL, destino_id TEXT NOT NULL,
    distancia_final_m REAL DEFAULT 0, ativo INTEGER DEFAULT 1, demo INTEGER DEFAULT 0,
    FOREIGN KEY(origem_id) REFERENCES locais(id), FOREIGN KEY(destino_id) REFERENCES locais(id));
CREATE TABLE IF NOT EXISTS rota_semaforos (
    rota_id TEXT NOT NULL, ordem INTEGER NOT NULL, semaforo_id TEXT NOT NULL,
    via TEXT NOT NULL DEFAULT 'PRINCIPAL', distancia_anterior_m REAL NOT NULL,
    PRIMARY KEY (rota_id, ordem),
    FOREIGN KEY(rota_id) REFERENCES rotas(id) ON DELETE CASCADE, FOREIGN KEY(semaforo_id) REFERENCES semaforos(id));
CREATE TABLE IF NOT EXISTS experimentos (
    id INTEGER PRIMARY KEY AUTOINCREMENT, criado_em TEXT, rota_id TEXT, repeticoes INTEGER, semente INTEGER,
    velocidade_kmh REAL, status TEXT DEFAULT 'EXECUTANDO', progresso INTEGER DEFAULT 0, resumo_json TEXT);
CREATE TABLE IF NOT EXISTS atendimentos (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ambulancia TEXT NOT NULL, rota_id TEXT, rota_nome TEXT,
    origem_id TEXT, destino_id TEXT, origem_nome TEXT, destino_nome TEXT,
    local_chamado_id TEXT, local_chamado_nome TEXT,
    nivel_emergencia TEXT DEFAULT 'ALTA', cenario TEXT DEFAULT 'COM_ONDA_VERDE',
    origem_dado TEXT DEFAULT 'SIMULACAO', experimento_id INTEGER, par_id INTEGER,
    iniciado_por TEXT, inicio TEXT NOT NULL, fim TEXT, status TEXT DEFAULT 'EM_ANDAMENTO',
    distancia_total_m REAL, duracao_s REAL, tempo_parado_s REAL DEFAULT 0, tempo_parado_semaforo_s REAL DEFAULT 0,
    numero_paradas INTEGER DEFAULT 0, velocidade_media_mps REAL, passagens_total INTEGER DEFAULT 0,
    ondas_cumpridas INTEGER DEFAULT 0, janelas_perdidas INTEGER DEFAULT 0, erro_eta_medio_s REAL,
    erro_eta_abs_medio_s REAL, fator_simulacao REAL DEFAULT 1, parametros_json TEXT,
    FOREIGN KEY(experimento_id) REFERENCES experimentos(id));
CREATE TABLE IF NOT EXISTS chamados (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ambulancia TEXT NOT NULL, local_id TEXT NOT NULL,
    nivel TEXT NOT NULL DEFAULT 'ALTA', cenario TEXT NOT NULL DEFAULT 'COM_ONDA_VERDE',
    status TEXT NOT NULL DEFAULT 'PENDENTE', criado_por TEXT NOT NULL, criado_em TEXT NOT NULL,
    atualizado_em TEXT NOT NULL, atendimento_id INTEGER,
    FOREIGN KEY(ambulancia) REFERENCES ambulancias(codigo), FOREIGN KEY(local_id) REFERENCES locais(id),
    FOREIGN KEY(atendimento_id) REFERENCES atendimentos(id));
CREATE INDEX IF NOT EXISTS ix_chamados_amb_status ON chamados(ambulancia, status);
CREATE INDEX IF NOT EXISTS ix_at_status ON atendimentos(status);
CREATE INDEX IF NOT EXISTS ix_at_exp ON atendimentos(experimento_id);
CREATE TABLE IF NOT EXISTS telemetria (
    id INTEGER PRIMARY KEY AUTOINCREMENT, atendimento_id INTEGER NOT NULL, t_s REAL, posicao_m REAL,
    velocidade_mps REAL, lat REAL, lon REAL, proximo_semaforo TEXT, eta_proximo_s REAL,
    FOREIGN KEY(atendimento_id) REFERENCES atendimentos(id));
CREATE INDEX IF NOT EXISTS ix_tel_at ON telemetria(atendimento_id);
CREATE TABLE IF NOT EXISTS etas (
    id INTEGER PRIMARY KEY AUTOINCREMENT, atendimento_id INTEGER NOT NULL, t_s REAL, semaforo_id TEXT,
    eta_s REAL, distancia_m REAL, luz TEXT, FOREIGN KEY(atendimento_id) REFERENCES atendimentos(id));
CREATE INDEX IF NOT EXISTS ix_eta_at ON etas(atendimento_id);
CREATE TABLE IF NOT EXISTS passagens (
    id INTEGER PRIMARY KEY AUTOINCREMENT, atendimento_id INTEGER NOT NULL, semaforo_id TEXT NOT NULL,
    ordem INTEGER, t_s REAL, eta_previsto_s REAL, eta_real_s REAL, erro_s REAL, erro_abs_s REAL,
    horizonte_s REAL, luz_na_passagem TEXT, onda_cumprida INTEGER, parou INTEGER, espera_s REAL,
    janela_perdida INTEGER DEFAULT 0, timestamp TEXT, FOREIGN KEY(atendimento_id) REFERENCES atendimentos(id));
CREATE INDEX IF NOT EXISTS ix_pas_at ON passagens(atendimento_id);
CREATE TABLE IF NOT EXISTS mudancas_fase (
    id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp TEXT NOT NULL, t_sim REAL, semaforo_id TEXT NOT NULL,
    fase_anterior TEXT, fase_nova TEXT, luz_principal TEXT, luz_transversal TEXT, motivo TEXT,
    atendimento_id INTEGER);
CREATE INDEX IF NOT EXISTS ix_mf_sem ON mudancas_fase(semaforo_id);
CREATE TABLE IF NOT EXISTS eventos (
    id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp TEXT NOT NULL, t_sim REAL, tipo TEXT NOT NULL,
    severidade TEXT DEFAULT 'INFO', semaforo_id TEXT, ambulancia TEXT, atendimento_id INTEGER,
    descricao TEXT, origem TEXT DEFAULT 'LIVE');
CREATE INDEX IF NOT EXISTS ix_ev_tipo ON eventos(tipo);
CREATE INDEX IF NOT EXISTS ix_ev_ts ON eventos(timestamp);
"""

TIMING_COLS = ("verde_principal_s", "verde_transversal_s", "amarelo_s", "entrelinha_s", "verde_minimo_s",
               "retencao_max_s", "deslocamento_s")


def now_str():
    return time.strftime("%Y-%m-%d %H:%M:%S")


class Database:
    def __init__(self, path):
        self.path = path
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=30.0)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        if path != ":memory:":
            self.conn.execute("PRAGMA journal_mode = WAL")
            self.conn.execute("PRAGMA synchronous = NORMAL")
        self.conn.execute("PRAGMA busy_timeout = 30000")
        with self._lock:
            self.conn.executescript(SCHEMA)
            self._migrate()

    def _migrate(self):
        """Atualiza bancos criados por versões anteriores SEM apagar nada (só acrescenta colunas)."""
        row = self.conn.execute("SELECT valor FROM meta WHERE chave = 'schema_version'").fetchone()
        atual = int(row["valor"]) if row else 0
        for tabela in ("semaforos", "locais"):                       # v2: origem da localização (real x fictícia)
            cols = [r["name"] for r in self.conn.execute(f"PRAGMA table_info({tabela})").fetchall()]
            if "georef" not in cols:
                self.conn.execute(f"ALTER TABLE {tabela} ADD COLUMN georef TEXT DEFAULT 'FICTICIO'")
        at_cols = [r["name"] for r in self.conn.execute("PRAGMA table_info(atendimentos)").fetchall()]
        for col in ("local_chamado_id", "local_chamado_nome"):
            if col not in at_cols:
                self.conn.execute(f"ALTER TABLE atendimentos ADD COLUMN {col} TEXT")
        if atual < SCHEMA_VERSION:
            self.conn.execute("INSERT OR REPLACE INTO meta(chave, valor) VALUES('schema_version', ?)", (str(SCHEMA_VERSION),))

    # ---------------------------------------------------------------- básico
    def execute(self, sql, params=()):
        with self._lock:
            cur = self.conn.execute(sql, params)
            return cur.lastrowid

    def executemany(self, sql, rows):
        with self._lock:
            self.conn.execute("BEGIN")
            try:
                self.conn.executemany(sql, rows)
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise

    def query(self, sql, params=()):
        with self._lock:
            return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def query_one(self, sql, params=()):
        rows = self.query(sql, params)
        return rows[0] if rows else None

    @contextmanager
    def transaction(self):
        with self._lock:
            self.conn.execute("BEGIN")
            try:
                yield
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise

    def close(self):
        with self._lock:
            self.conn.close()

    # -------------------------------------------------------------- usuários
    def create_user(self, usuario, senha, nome=None, papel="ADMIN"):
        self.execute("INSERT INTO usuarios(usuario, nome, senha_hash, papel) VALUES(?,?,?,?)",
                     (usuario, nome or usuario, generate_password_hash(senha), papel))

    def check_user(self, usuario, senha):
        u = self.query_one("SELECT * FROM usuarios WHERE usuario = ? AND ativo = 1", (usuario,))
        if u and check_password_hash(u["senha_hash"], senha):
            return u
        return None

    def set_user_password(self, usuario, senha):
        self.execute("UPDATE usuarios SET senha_hash = ? WHERE usuario = ?", (generate_password_hash(senha), usuario))

    def user_has_password(self, usuario, senha):
        u = self.query_one("SELECT senha_hash FROM usuarios WHERE usuario = ? AND ativo = 1", (usuario,))
        return bool(u and check_password_hash(u["senha_hash"], senha))

    def count_users(self):
        return self.query_one("SELECT COUNT(*) AS n FROM usuarios")["n"]

    # ------------------------------------------------------------ ambulâncias
    def list_ambulancias(self):
        return self.query("SELECT id, codigo, nome, placa, tipo, ativo, demo, criado_em FROM ambulancias "
                          "WHERE ativo = 1 ORDER BY codigo")

    def get_ambulancia(self, codigo):
        return self.query_one("SELECT id, codigo, nome, placa, tipo, ativo, demo, criado_em FROM ambulancias "
                              "WHERE codigo = ? AND ativo = 1", (codigo,))

    def create_ambulancia(self, codigo, nome, placa, tipo, pin, demo=0):
        if self.query_one("SELECT 1 FROM ambulancias WHERE codigo = ?", (codigo,)):
            raise ValueError(f"Já existe uma ambulância com o identificador {codigo}.")
        self.execute("INSERT INTO ambulancias(codigo, nome, placa, tipo, pin_hash, demo, criado_em) VALUES(?,?,?,?,?,?,?)",
                     (codigo, nome, placa, tipo, generate_password_hash(pin), demo, now_str()))

    def update_ambulancia(self, codigo, nome=None, placa=None, tipo=None, pin=None):
        if not self.get_ambulancia(codigo):
            raise KeyError(codigo)
        self.execute("UPDATE ambulancias SET nome = COALESCE(?, nome), placa = COALESCE(?, placa), "
                     "tipo = COALESCE(?, tipo) WHERE codigo = ?", (nome, placa, tipo, codigo))
        if pin:
            self.execute("UPDATE ambulancias SET pin_hash = ? WHERE codigo = ?", (generate_password_hash(pin), codigo))

    def delete_ambulancia(self, codigo):
        """Remove de vez se não há histórico; senão apenas inativa (o histórico precisa continuar válido)."""
        if not self.get_ambulancia(codigo):
            raise KeyError(codigo)
        if self.query_one("SELECT 1 FROM atendimentos WHERE ambulancia = ?", (codigo,)):
            self.execute("UPDATE ambulancias SET ativo = 0 WHERE codigo = ?", (codigo,))
            return "inativada"
        self.execute("DELETE FROM ambulancias WHERE codigo = ?", (codigo,))
        return "removida"

    def check_pin(self, codigo, pin):
        row = self.query_one("SELECT pin_hash FROM ambulancias WHERE codigo = ? AND ativo = 1", (codigo,))
        return bool(row and check_password_hash(row["pin_hash"], pin))

    # ----------------------------------------------------------------- locais
    def list_locais(self, include_chamados=True):
        sql = "SELECT * FROM locais"
        if not include_chamados:
            sql += " WHERE tipo != 'CHAMADO'"
        return self.query(sql + " ORDER BY nome")

    def get_local(self, lid):
        return self.query_one("SELECT * FROM locais WHERE id = ?", (lid,))

    def save_local(self, lid, nome, tipo, lat, lon, demo=0, create=True, georef="FICTICIO"):
        if create:
            if self.get_local(lid):
                raise ValueError(f"Já existe um local com o identificador {lid}.")
            self.execute("INSERT INTO locais(id, nome, tipo, lat, lon, demo, georef) VALUES(?,?,?,?,?,?,?)",
                         (lid, nome, tipo, lat, lon, demo, georef))
        else:
            self.execute("UPDATE locais SET nome=?, tipo=?, lat=?, lon=?, georef=? WHERE id=?",
                         (nome, tipo, lat, lon, georef, lid))

    def delete_local(self, lid):
        if self.query_one("SELECT 1 FROM rotas WHERE origem_id = ? OR destino_id = ?", (lid, lid)):
            raise ValueError("Este local é origem ou destino de uma rota. Altere ou exclua a rota primeiro.")
        self.execute("DELETE FROM locais WHERE id = ?", (lid,))

    # -------------------------------------------------------------- semáforos
    def list_semaforos(self):
        return self.query("SELECT * FROM semaforos WHERE ativo = 1 ORDER BY length(id), id")

    def get_semaforo(self, sid):
        return self.query_one("SELECT * FROM semaforos WHERE id = ? AND ativo = 1", (sid,))

    def next_semaforo_id(self):
        nums = [int(r["id"][1:]) for r in self.query("SELECT id FROM semaforos") if r["id"][1:].isdigit()]
        return f"S{(max(nums) + 1) if nums else 1}"

    def save_semaforo(self, d, create=True):
        cols = ["nome", "lat", "lon", "via_principal", "via_transversal", "georef", *TIMING_COLS]
        d = {"georef": "FICTICIO", **d}                  # padrão conservador: nunca presumir que a posição é real
        if create:
            if self.query_one("SELECT 1 FROM semaforos WHERE id = ?", (d["id"],)):
                raise ValueError(f"Já existe um cruzamento com o identificador {d['id']}.")
            self.execute(f"INSERT INTO semaforos(id, {', '.join(cols)}, demo) VALUES(?, {', '.join('?' * len(cols))}, ?)",
                         (d["id"], *[d[c] for c in cols], d.get("demo", 0)))
        else:
            self.execute(f"UPDATE semaforos SET {', '.join(c + '=?' for c in cols)} WHERE id = ?",
                         (*[d[c] for c in cols], d["id"]))

    def delete_semaforo(self, sid):
        rotas = self.query("SELECT DISTINCT rota_id FROM rota_semaforos WHERE semaforo_id = ?", (sid,))
        if rotas:
            raise ValueError("Este cruzamento faz parte das rotas: " + ", ".join(r["rota_id"] for r in rotas)
                             + ". Remova-o das rotas primeiro.")
        self.execute("DELETE FROM semaforos WHERE id = ?", (sid,))

    # ------------------------------------------------------------------ rotas
    def get_rota(self, rid):
        r = self.query_one("SELECT * FROM rotas WHERE id = ? AND ativo = 1", (rid,))
        if not r:
            return None
        o, d = self.get_local(r["origem_id"]), self.get_local(r["destino_id"])
        paradas = self.query(
            "SELECT rs.ordem, rs.semaforo_id, rs.via, rs.distancia_anterior_m, s.nome, s.lat, s.lon, s.georef "
            "FROM rota_semaforos rs JOIN semaforos s ON s.id = rs.semaforo_id WHERE rs.rota_id = ? ORDER BY rs.ordem",
            (rid,))
        total = sum(p["distancia_anterior_m"] for p in paradas) + (r["distancia_final_m"] or 0)
        refs = [p["georef"] for p in ([o, d] + list(paradas)) if p]
        georef = ("REAL" if refs and all(x == "REAL" for x in refs) else
                  "APROXIMADO" if "APROXIMADO" in refs else "FICTICIO")
        return {"georef": georef, "id": r["id"], "nome": r["nome"], "origem": o, "destino": d, "origem_id": r["origem_id"],
                "destino_id": r["destino_id"], "distancia_final_m": r["distancia_final_m"], "paradas": paradas,
                "distancia_total_m": round(total, 1), "demo": r["demo"]}

    def list_rotas(self):
        return [self.get_rota(r["id"]) for r in self.query("SELECT id FROM rotas WHERE ativo = 1 ORDER BY id")]

    def save_rota(self, rid, nome, origem_id, destino_id, distancia_final_m, paradas, demo=0, create=True):
        with self.transaction():
            if create:
                if self.query_one("SELECT 1 FROM rotas WHERE id = ?", (rid,)):
                    raise ValueError(f"Já existe uma rota com o identificador {rid}.")
                self.conn.execute("INSERT INTO rotas(id, nome, origem_id, destino_id, distancia_final_m, demo) "
                                  "VALUES(?,?,?,?,?,?)", (rid, nome, origem_id, destino_id, distancia_final_m, demo))
            else:
                self.conn.execute("UPDATE rotas SET nome=?, origem_id=?, destino_id=?, distancia_final_m=?, ativo=1 "
                                  "WHERE id=?", (nome, origem_id, destino_id, distancia_final_m, rid))
                self.conn.execute("DELETE FROM rota_semaforos WHERE rota_id = ?", (rid,))
            for i, p in enumerate(paradas):
                self.conn.execute("INSERT INTO rota_semaforos(rota_id, ordem, semaforo_id, via, distancia_anterior_m) "
                                  "VALUES(?,?,?,?,?)", (rid, i, p["semaforo_id"], p["via"], p["distancia_anterior_m"]))

    def delete_rota(self, rid):
        if self.query_one("SELECT 1 FROM atendimentos WHERE rota_id = ?", (rid,)):
            self.execute("UPDATE rotas SET ativo = 0 WHERE id = ?", (rid,))
            return "inativada"
        self.execute("DELETE FROM rota_semaforos WHERE rota_id = ?", (rid,))
        self.execute("DELETE FROM rotas WHERE id = ?", (rid,))
        return "removida"

    # ------------------------------------------------------------ atendimentos
    def create_atendimento(self, d):
        cols = ["ambulancia", "rota_id", "rota_nome", "origem_id", "destino_id", "origem_nome", "destino_nome",
                "local_chamado_id", "local_chamado_nome",
                "nivel_emergencia", "cenario", "origem_dado", "experimento_id", "par_id", "iniciado_por",
                "distancia_total_m", "fator_simulacao", "parametros_json"]
        vals = [d.get(c) for c in cols]
        return self.execute(f"INSERT INTO atendimentos(inicio, {', '.join(cols)}) VALUES(?, {', '.join('?' * len(cols))})",
                            (now_str(), *vals))

    # -------------------------------------------------------------- chamados
    def create_chamado(self, d):
        stamp = now_str()
        return self.execute("INSERT INTO chamados(ambulancia, local_id, nivel, cenario, criado_por, criado_em, atualizado_em) "
                            "VALUES(?,?,?,?,?,?,?)", (d["ambulancia"], d["local_id"], d["nivel"], d["cenario"],
                            d["criado_por"], stamp, stamp))

    def get_chamado(self, cid):
        return self.query_one("SELECT c.*, l.nome AS local_nome FROM chamados c JOIN locais l ON l.id=c.local_id WHERE c.id=?", (cid,))

    def list_chamados(self, ambulancia=None):
        sql = "SELECT c.*, l.nome AS local_nome FROM chamados c JOIN locais l ON l.id=c.local_id"
        params = ()
        if ambulancia:
            sql += " WHERE c.ambulancia=?"; params = (ambulancia,)
        return self.query(sql + " ORDER BY CASE c.status WHEN 'PENDENTE' THEN 0 ELSE 1 END, c.criado_em DESC, c.id DESC", params)

    def set_chamado_status(self, cid, status, atendimento_id=None, expected="PENDENTE"):
        with self._lock:
            cur = self.conn.execute("UPDATE chamados SET status=?, atendimento_id=COALESCE(?, atendimento_id), atualizado_em=? "
                                    "WHERE id=? AND status=?", (status, atendimento_id, now_str(), cid, expected))
            return cur.rowcount

    def finish_atendimento(self, aid, fields):
        sets = ", ".join(f"{k} = ?" for k in fields)
        self.execute(f"UPDATE atendimentos SET fim = ?, {sets} WHERE id = ?", (now_str(), *fields.values(), aid))

    def update_atendimento_destination(self, aid, destino_id, destino_nome, rota_nome, distancia_total_m):
        self.execute("UPDATE atendimentos SET destino_id=?, destino_nome=?, rota_nome=?, distancia_total_m=? WHERE id=?",
                     (destino_id, destino_nome, rota_nome, distancia_total_m, aid))

    def update_atendimento_route(self, aid, rota_nome, distancia_total_m):
        self.execute("UPDATE atendimentos SET rota_nome=?, distancia_total_m=? WHERE id=?",
                     (rota_nome, distancia_total_m, aid))

    def get_atendimento(self, aid):
        return self.query_one("SELECT * FROM atendimentos WHERE id = ?", (aid,))

    def list_atendimentos(self, ambulancia=None, status=None, cenario=None, origem_dado=None, de=None, ate=None,
                          limit=200, offset=0):
        sql, p = "SELECT * FROM atendimentos WHERE 1=1", []
        for col, val in (("ambulancia", ambulancia), ("status", status), ("cenario", cenario),
                         ("origem_dado", origem_dado)):
            if val:
                sql += f" AND {col} = ?"
                p.append(val)
        if de:
            sql += " AND inicio >= ?"
            p.append(de)
        if ate:
            sql += " AND inicio <= ?"
            p.append(ate + (" 23:59:59" if len(ate) == 10 else ""))
        sql += " ORDER BY id DESC LIMIT ? OFFSET ?"
        return self.query(sql, (*p, limit, offset))

    # ----------------------------------------------------------------- eventos
    def list_eventos(self, tipo=None, semaforo=None, ambulancia=None, severidade=None, de=None, ate=None,
                     atendimento_id=None, after_id=None, limit=200, origem="LIVE"):
        sql, p = "SELECT * FROM eventos WHERE 1=1", []
        if origem:
            sql += " AND origem = ?"
            p.append(origem)
        if severidade and "," in severidade:                     # ex.: ALERTA,ERRO
            sev = [x.strip() for x in severidade.split(",") if x.strip()][:4]
            sql += f" AND severidade IN ({','.join('?' * len(sev))})"
            p.extend(sev)
            severidade = None
        for col, val in (("tipo", tipo), ("semaforo_id", semaforo), ("ambulancia", ambulancia),
                         ("severidade", severidade), ("atendimento_id", atendimento_id)):
            if val:
                sql += f" AND {col} = ?"
                p.append(val)
        if de:
            sql += " AND timestamp >= ?"
            p.append(de.replace("T", " "))
        if ate:
            sql += " AND timestamp <= ?"
            p.append(ate.replace("T", " ") + (" 23:59:59" if len(ate) == 10 else ""))
        if after_id:
            sql += " AND id > ?"
            p.append(after_id)
        sql += " ORDER BY id DESC LIMIT ?"
        return self.query(sql, (*p, min(int(limit), 2000)))

    def purge_idle(self, days):
        """Remove registros OCIOSOS (sem atendimento) mais antigos que `days` dias. days <= 0: não apaga nada."""
        if not days or days <= 0:
            return
        cut = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - days * 86400))
        self.execute("DELETE FROM mudancas_fase WHERE atendimento_id IS NULL AND timestamp < ?", (cut,))
        self.execute("DELETE FROM eventos WHERE atendimento_id IS NULL AND timestamp < ? "
                     "AND tipo LIKE 'SEMAFORO_%'", (cut,))

    def interrupt_orphans(self):
        """Atendimentos/experimentos que ficaram em andamento porque o servidor caiu não podem ficar "presos"."""
        self.execute("UPDATE atendimentos SET status='INTERROMPIDO', fim=? WHERE status='EM_ANDAMENTO'", (now_str(),))
        self.execute("UPDATE experimentos SET status='FALHOU', resumo_json=? WHERE status='EXECUTANDO'",
                     ('{"erro": "interrompido pelo encerramento do servidor"}',))
