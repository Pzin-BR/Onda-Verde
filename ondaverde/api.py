# -*- coding: utf-8 -*-
"""API REST + SSE. Todas as rotas (exceto login) exigem sessão; permissões: ADMIN (operador) x EQUIPE."""
import json
import queue
import re
import threading
import time
import uuid
from functools import wraps

from flask import Blueprint, Response, current_app, jsonify, request, session, stream_with_context

from . import config as C
from . import experiments, metrics, reports
from .phase_engine import AXIS_FROM_NAME, validate_timing
from .world import WorldError

bp = Blueprint("api", __name__, url_prefix="/api")
CODE_RE = re.compile(r"^[A-Za-z0-9_-]{2,20}$")
TIPOS_AMB = ("USA", "USB", "MOTO", "OUTRO")
KNOWN_EVENT_TYPES = [
    "SISTEMA_INICIADO", "SISTEMA_EMERGENCIA", "SISTEMA_NORMAL", "AMBULANCIA_CADASTRADA", "AMBULANCIA_EDITADA",
    "AMBULANCIA_EXCLUIDA", "ATENDIMENTO_INICIADO", "DESLOCAMENTO_INICIADO", "DESLOCAMENTO_PAUSADO",
    "CHAMADO_ENVIADO", "CHAMADO_ACEITO", "CHAMADO_RECUSADO", "ROTA_NAO_CALCULADA",
    "DESLOCAMENTO_RETOMADO", "VELOCIDADE_ALTERADA", "PARADA_SIMULADA", "ETA_RECALCULADO", "PRIORIDADE_CONCEDIDA",
    "PRIORIDADE_RECUSADA", "SEMAFORO_VERDE", "SEMAFORO_AMARELO", "SEMAFORO_VERMELHO", "PASSAGEM", "JANELA_PERDIDA",
    "CHEGADA_AO_CHAMADO", "DESTINO_HOSPITAL_DEFINIDO", "ROTA_RECALCULADA",
    "PRIORIDADE_ENCERRADA", "ATENDIMENTO_CONCLUIDO", "ATENDIMENTO_ENCERRADO", "RETENCAO_MAXIMA", "CONFIG_ALTERADA",
    "ERRO"]


def ctx():
    return current_app.extensions["ov"]


def err(msg, code=400):
    return jsonify({"erro": msg}), code


@bp.errorhandler(WorldError)
def _world_error(e):
    return err(str(e), e.code)


@bp.errorhandler(Exception)
def _unexpected(e):
    from werkzeug.exceptions import HTTPException
    if isinstance(e, HTTPException):
        return err(e.description, e.code)
    current_app.logger.exception("erro inesperado na API")
    try:
        ctx().world.emit("ERRO", f"Falha inesperada na API: {type(e).__name__}: {e}", "ERRO")
    except Exception:
        pass
    return err("Erro interno do servidor.", 500)


@bp.before_request
def _csrf_guard():
    # defesa simples contra CSRF: requisições que alteram dados precisam deste cabeçalho (formulários cruzados não o enviam)
    if request.method in ("POST", "PUT", "DELETE") and request.headers.get("X-Requested-With") != "ondaverde":
        return err("Cabeçalho X-Requested-With ausente.", 400)


def login_required(papel=None):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if "papel" not in session:
                return err("Faça login para continuar.", 401)
            if papel and session["papel"] != papel:
                return err("Seu perfil não tem permissão para esta ação.", 403)
            return fn(*a, **kw)
        return wrapper
    return deco


def body():
    d = request.get_json(silent=True)
    if not isinstance(d, dict):
        raise WorldError("Corpo da requisição deve ser um JSON válido.")
    return d


def _s(d, key, maxlen=80, required=True, default=None):
    v = d.get(key, default)
    if v is None or (isinstance(v, str) and not v.strip()):
        if required:
            raise WorldError(f"O campo '{key}' é obrigatório.")
        return default
    v = str(v).strip()
    if len(v) > maxlen:
        raise WorldError(f"O campo '{key}' deve ter no máximo {maxlen} caracteres.")
    return v


def _num(d, key, lo, hi, required=True, default=None):
    v = d.get(key, default)
    if v is None or v == "":
        if required:
            raise WorldError(f"O campo '{key}' é obrigatório.")
        return default
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise WorldError(f"O campo '{key}' deve ser numérico.")
    if v != v or not lo <= v <= hi:
        raise WorldError(f"O campo '{key}' deve estar entre {lo} e {hi}.")
    return v


# ============================================================ autenticação
_fails, _fails_lock = {}, threading.Lock()
MAX_TRIES = 8            # tentativas falhas por minuto, por (IP + conta) e por IP


def _rate_limited(keys):
    now = time.time()
    with _fails_lock:
        return any(len([t for t in _fails.get(k, []) if now - t < 60]) >= MAX_TRIES for k in keys)


def _register_fail(keys):
    now = time.time()
    with _fails_lock:
        for k in keys:
            _fails[k] = [t for t in _fails.get(k, []) if now - t < 60] + [now]


def _clear_fails(keys):
    with _fails_lock:
        for k in keys:
            _fails.pop(k, None)


@bp.get("/auth/config")
def auth_config():
    """Público: informa apenas o modo (para a tela de login). Nunca devolve credenciais."""
    return jsonify({"demo": ctx().demo})


@bp.post("/auth/login")
def login():
    d = body()
    ip = request.remote_addr or "?"
    c = ctx()
    tipo = d.get("tipo", "ADMIN")
    ident = str(d.get("usuario" if tipo == "ADMIN" else "codigo", "")).strip().lower()[:40]
    keys = [f"ip:{ip}", f"conta:{ip}:{ident}", f"conta:{ident}"]            # por IP, por IP+conta e por conta
    if _rate_limited(keys):
        return err("Muitas tentativas. Aguarde um minuto.", 429)
    if tipo == "ADMIN":
        u = c.db.check_user(str(d.get("usuario", "")).strip(), str(d.get("senha", "")))
        if u:
            session.clear()
            session.update({"papel": "ADMIN", "usuario": u["usuario"], "nome": u["nome"], "ambulancia": None})
    elif tipo == "EQUIPE":
        codigo, pin = str(d.get("codigo", "")).strip().upper(), str(d.get("pin", ""))
        u = c.db.get_ambulancia(codigo) if c.db.check_pin(codigo, pin) else None
        if u:
            session.clear()
            session.update({"papel": "EQUIPE", "usuario": codigo, "nome": u["nome"] or codigo, "ambulancia": codigo})
    else:
        return err("Tipo de acesso inválido.")
    if "papel" not in session:
        _register_fail(keys)
        return err("Credenciais inválidas.", 401)
    session.permanent = True
    _clear_fails(keys)
    return jsonify(_me())


def _me():
    out = {"papel": session["papel"], "usuario": session["usuario"], "nome": session.get("nome"),
           "ambulancia": session.get("ambulancia"), "modo": "local" if ctx().demo else "production"}
    if session["papel"] == "ADMIN" and ctx().demo:
        out["senha_padrao"] = ctx().db.user_has_password(session["usuario"], C.DEMO_ADMIN_PASSWORD)
    return out


@bp.post("/auth/senha")
@login_required("ADMIN")
def change_password():
    d = body()
    atual, nova = str(d.get("atual", "")), str(d.get("nova", ""))
    db = ctx().db
    if not db.check_user(session["usuario"], atual):
        _register_fail([f"conta:{session['usuario'].lower()}"])
        return err("A senha atual está incorreta.", 403)
    if len(nova) < C.MIN_PASSWORD_LEN:
        return err(f"A nova senha deve ter pelo menos {C.MIN_PASSWORD_LEN} caracteres.")
    if nova == atual or nova.lower() in ("admin123", "password", "senha123456"):
        return err("Escolha uma senha diferente da atual e que não seja uma senha comum.")
    db.set_user_password(session["usuario"], nova)
    ctx().world.emit("CONFIG_ALTERADA", f"Senha do usuário {session['usuario']} alterada.", "INFO")
    return jsonify({"ok": True})


@bp.post("/auth/logout")
def logout():
    session.clear()
    return jsonify({"ok": True})


@bp.get("/auth/me")
def me():
    if "papel" not in session:
        return err("Não autenticado.", 401)
    return jsonify(_me())


@bp.get("/maps/config")
@login_required()
def maps_config():
    if not C.GOOGLE_MAPS_JS_API_KEY:
        raise WorldError("Configure GOOGLE_MAPS_JS_API_KEY para carregar o Google Maps.", 503)
    return jsonify({"api_key": C.GOOGLE_MAPS_JS_API_KEY})


# ===================================================== estado em tempo real
def _only():
    return session.get("ambulancia") if session.get("papel") == "EQUIPE" else None


@bp.get("/estado")
@login_required()
def estado():
    return jsonify(ctx().cache.get(_only()))


@bp.get("/stream")
@login_required()
def stream():
    c, only = ctx(), _only()
    q = c.bus.subscribe()

    def visible(ev):
        return only is None or ev.get("ambulancia") == only

    @stream_with_context
    def gen():
        try:
            yield "retry: 1500\n\n"
            for ev in list(c.bus.recent)[-60:]:
                if visible(ev):
                    yield f"event: evento\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
            last_state = last_beat = 0.0
            while True:
                try:
                    ev = q.get(timeout=C.STREAM_PERIOD_S / 2)
                    if visible(ev):
                        yield f"event: evento\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
                except queue.Empty:
                    pass
                now = time.monotonic()
                if now - last_state >= C.STREAM_PERIOD_S:
                    last_state = now
                    yield f"event: estado\ndata: {json.dumps(c.cache.get(only), ensure_ascii=False)}\n\n"
                if now - last_beat >= 15:
                    last_beat = now
                    yield ": ping\n\n"
                if c.stopping.is_set():
                    return
        finally:
            c.bus.unsubscribe(q)

    return Response(gen(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"})


@bp.get("/eventos")
@login_required()
def eventos():
    a = request.args
    amb = a.get("ambulancia")
    if session["papel"] == "EQUIPE":
        amb = session["ambulancia"]
    rows = ctx().db.list_eventos(tipo=a.get("tipo"), semaforo=a.get("semaforo"), ambulancia=amb,
                                 severidade=a.get("severidade"), de=a.get("de"), ate=a.get("ate"),
                                 after_id=a.get("depois_de", type=int), limit=a.get("limite", 200, type=int))
    return jsonify({"eventos": rows, "tipos": KNOWN_EVENT_TYPES})


# ============================================================ simulação
@bp.get("/simulacao")
@login_required()
def sim_info():
    w = ctx().world
    return jsonify({"fator": w.factor, "fatores": list(C.ALLOWED_SIM_FACTORS), "t_sim": round(w.t, 1), "modo": w.mode})


@bp.post("/simulacao/fator")
@login_required("ADMIN")
def sim_factor():
    f = _num(body(), "fator", 0.1, 50)
    if f not in C.ALLOWED_SIM_FACTORS:
        raise WorldError("Fator não permitido. Use: " + ", ".join(f"{x:g}x" for x in C.ALLOWED_SIM_FACTORS))
    w = ctx().world
    w.factor = f
    w.emit("CONFIG_ALTERADA", f"Velocidade da simulação alterada para {f:g}x.", "INFO")
    return jsonify({"fator": f})


# ========================================================== ambulâncias
@bp.get("/ambulancias")
@login_required()
def amb_list():
    rows = ctx().db.list_ambulancias()
    if session["papel"] == "EQUIPE":
        rows = [r for r in rows if r["codigo"] == session["ambulancia"]]
    ativos = set(ctx().world.vehicles)
    for r in rows:
        r["em_atendimento"] = r["codigo"] in ativos
    return jsonify(rows)


def _amb_fields(d, create):
    codigo = _s(d, "codigo", 20, create).upper() if create else None
    if create and not CODE_RE.match(codigo):
        raise WorldError("O identificador deve ter de 2 a 20 caracteres (letras, números, - ou _).")
    nome = _s(d, "nome", 60, required=create)
    placa = _s(d, "placa", 10, required=False)
    tipo = _s(d, "tipo", 10, required=False, default="USA" if create else None)
    if tipo and tipo.upper() not in TIPOS_AMB:
        raise WorldError("Tipo inválido. Use: " + ", ".join(TIPOS_AMB))
    pin = d.get("pin")
    pin = str(pin).strip() if pin not in (None, "") else None
    if (create or pin) and not (pin and pin.isdigit() and 4 <= len(pin) <= 8):
        raise WorldError("O PIN deve ter de 4 a 8 dígitos.")
    return codigo, nome, placa, (tipo.upper() if tipo else None), pin


@bp.post("/ambulancias")
@login_required("ADMIN")
def amb_create():
    c = ctx()
    codigo, nome, placa, tipo, pin = _amb_fields(body(), True)
    try:
        c.db.create_ambulancia(codigo, nome, placa, tipo, pin)
    except ValueError as e:
        raise WorldError(str(e), 409)
    c.world.emit("AMBULANCIA_CADASTRADA", f"Ambulância {codigo} ({nome}) cadastrada por {session['usuario']}.", "SUCESSO", amb=codigo)
    return jsonify(c.db.get_ambulancia(codigo)), 201


@bp.put("/ambulancias/<codigo>")
@login_required("ADMIN")
def amb_update(codigo):
    c = ctx()
    _, nome, placa, tipo, pin = _amb_fields(body(), False)
    try:
        c.db.update_ambulancia(codigo, nome, placa, tipo, pin)
    except KeyError:
        raise WorldError("Ambulância não encontrada.", 404)
    c.world.emit("AMBULANCIA_EDITADA", f"Ambulância {codigo} editada por {session['usuario']}"
                 f"{' (PIN alterado)' if pin else ''}.", "INFO", amb=codigo)
    return jsonify(c.db.get_ambulancia(codigo))


@bp.delete("/ambulancias/<codigo>")
@login_required("ADMIN")
def amb_delete(codigo):
    c = ctx()
    if codigo in c.world.vehicles:
        raise WorldError("A ambulância está em atendimento. Encerre o atendimento antes de excluí-la.", 409)
    try:
        res = c.db.delete_ambulancia(codigo)
    except KeyError:
        raise WorldError("Ambulância não encontrada.", 404)
    c.world.emit("AMBULANCIA_EXCLUIDA", f"Ambulância {codigo} {res} por {session['usuario']}"
                 f"{' (histórico preservado)' if res == 'inativada' else ''}.", "ALERTA", amb=codigo)
    return jsonify({"resultado": res})


# ================================================================ locais
@bp.get("/locais")
@login_required()
def locais_list():
    return jsonify(ctx().db.list_locais(include_chamados=False))


def _georef(d, default="FICTICIO"):
    g = str(d.get("georef", default)).upper()
    if g not in ("REAL", "APROXIMADO", "FICTICIO"):
        raise WorldError("georef deve ser REAL (conferida), APROXIMADO (referência pública) ou FICTICIO (demonstração).")
    return g


def _local_fields(d):
    return (_s(d, "nome", 80), _s(d, "tipo", 20, required=False, default="PONTO").upper(),
            _num(d, "lat", -90, 90), _num(d, "lon", -180, 180), _georef(d))


@bp.post("/locais")
@login_required("ADMIN")
def locais_create():
    d = body()
    lid = _s(d, "id", 20).upper()
    if not CODE_RE.match(lid):
        raise WorldError("Identificador inválido (2 a 20 caracteres: letras, números, - ou _).")
    nome, tipo, lat, lon, georef = _local_fields(d)
    try:
        ctx().db.save_local(lid, nome, tipo, lat, lon, georef=georef)
    except ValueError as e:
        raise WorldError(str(e), 409)
    ctx().world.emit("CONFIG_ALTERADA", f"Local {lid} ({nome}) cadastrado.", "INFO")
    return jsonify(ctx().db.get_local(lid)), 201


@bp.put("/locais/<lid>")
@login_required("ADMIN")
def locais_update(lid):
    if not ctx().db.get_local(lid):
        raise WorldError("Local não encontrado.", 404)
    nome, tipo, lat, lon, georef = _local_fields(body())
    ctx().db.save_local(lid, nome, tipo, lat, lon, create=False, georef=georef)
    ctx().world.reload_network()
    ctx().world.emit("CONFIG_ALTERADA", f"Local {lid} editado.", "INFO")
    return jsonify(ctx().db.get_local(lid))


@bp.delete("/locais/<lid>")
@login_required("ADMIN")
def locais_delete(lid):
    if not ctx().db.get_local(lid):
        raise WorldError("Local não encontrado.", 404)
    try:
        ctx().db.delete_local(lid)
    except ValueError as e:
        raise WorldError(str(e), 409)
    ctx().world.emit("CONFIG_ALTERADA", f"Local {lid} excluído.", "INFO")
    return jsonify({"ok": True})


# ============================================================ semáforos
@bp.get("/semaforos")
@login_required()
def sem_list():
    return jsonify(ctx().db.list_semaforos())


def _sem_fields(d, sid, georef_default="FICTICIO"):
    t = validate_timing({k: d.get(k, v) for k, v in
                         {"verde_principal_s": 25, "verde_transversal_s": 18, "amarelo_s": 3, "entrelinha_s": 2,
                          "verde_minimo_s": 8, "retencao_max_s": 45, "deslocamento_s": 0}.items()})
    return {"id": sid, "nome": _s(d, "nome", 40, required=False, default=sid), "lat": _num(d, "lat", -90, 90),
            "lon": _num(d, "lon", -180, 180), "via_principal": _s(d, "via_principal", 60, required=False, default="Via principal"),
            "via_transversal": _s(d, "via_transversal", 60, required=False, default="Via transversal"),
            "georef": _georef(d, georef_default), **t}


@bp.post("/semaforos")
@login_required("ADMIN")
def sem_create():
    c = ctx()
    d = body()
    sid = _s(d, "id", 10, required=False) or c.db.next_semaforo_id()
    sid = sid.upper()
    if not CODE_RE.match(sid):
        raise WorldError("Identificador inválido.")
    try:
        row = _sem_fields(d, sid)
        c.db.save_semaforo(row)
    except ValueError as e:
        raise WorldError(str(e), 409 if "Já existe" in str(e) else 400)
    c.world.reload_network()
    c.world.emit("CONFIG_ALTERADA", f"Cruzamento {sid} cadastrado.", "SUCESSO", sid=sid)
    return jsonify(c.db.get_semaforo(sid)), 201


@bp.put("/semaforos/<sid>")
@login_required("ADMIN")
def sem_update(sid):
    c = ctx()
    if not c.db.get_semaforo(sid):
        raise WorldError("Cruzamento não encontrado.", 404)
    try:
        row = _sem_fields(body(), sid, c.db.get_semaforo(sid)["georef"])
    except ValueError as e:
        raise WorldError(str(e))
    c.db.save_semaforo(row, create=False)
    c.world.reload_network()
    c.world.emit("CONFIG_ALTERADA", f"Cruzamento {sid} editado (novos tempos valem a partir do próximo ciclo).",
                 "INFO", sid=sid)
    return jsonify(c.db.get_semaforo(sid))


@bp.delete("/semaforos/<sid>")
@login_required("ADMIN")
def sem_delete(sid):
    c = ctx()
    if not c.db.get_semaforo(sid):
        raise WorldError("Cruzamento não encontrado.", 404)
    try:
        c.db.delete_semaforo(sid)
    except ValueError as e:
        raise WorldError(str(e), 409)
    c.world.reload_network()
    c.world.emit("CONFIG_ALTERADA", f"Cruzamento {sid} excluído.", "ALERTA", sid=sid)
    return jsonify({"ok": True})


# ================================================================ rotas
@bp.get("/rotas")
@login_required()
def rotas_list():
    return jsonify(ctx().db.list_rotas())


@bp.get("/rotas/buscar")
@login_required()
def rotas_search():
    o, d = request.args.get("origem"), request.args.get("destino")
    if not o or not d:
        raise WorldError("Informe origem e destino.")
    rows = [r for r in ctx().db.list_rotas() if r["origem_id"] == o and r["destino_id"] == d]
    rows.sort(key=lambda r: r["distancia_total_m"])
    return jsonify(rows)


@bp.get("/rotas/automatica")
@login_required()
def rotas_automatica():
    call_id = request.args.get("local_chamado")
    if not call_id:
        raise WorldError("Informe o local do chamado.")
    route = ctx().world.calculate_route(call_id)
    route["sugestao_adaptativa"] = True
    route["criterio_sugestao"] = ("Google Routes API: TRAFFIC_AWARE_OPTIMAL, com trânsito atual quando disponível"
                                  if route.get("provedor_rotas") == "google" else "OSRM: perfil de menor tempo estimado")
    return jsonify(route)


def _rota_fields(c, d):
    origem, destino = _s(d, "origem_id", 20), _s(d, "destino_id", 20)
    if origem == destino:
        raise WorldError("Origem e destino devem ser diferentes.")
    if not c.db.get_local(origem) or not c.db.get_local(destino):
        raise WorldError("Origem ou destino inexistente.", 404)
    paradas = d.get("paradas")
    if not isinstance(paradas, list) or not paradas:
        raise WorldError("A rota precisa ter pelo menos um cruzamento.")
    if len(paradas) > 40:
        raise WorldError("Máximo de 40 cruzamentos por rota.")
    out = []
    for i, p in enumerate(paradas, 1):
        if not isinstance(p, dict):
            raise WorldError(f"Cruzamento #{i} inválido.")
        sid = str(p.get("semaforo_id", "")).strip().upper()
        if not c.db.get_semaforo(sid):
            raise WorldError(f"Cruzamento #{i}: '{sid}' não existe.", 404)
        via = str(p.get("via", "PRINCIPAL")).upper()
        if via not in AXIS_FROM_NAME:
            raise WorldError(f"Cruzamento #{i}: via deve ser PRINCIPAL ou TRANSVERSAL.")
        if out and out[-1]["semaforo_id"] == sid:
            raise WorldError(f"Cruzamento #{i}: o mesmo semáforo não pode aparecer duas vezes seguidas.")
        out.append({"semaforo_id": sid, "via": via,
                    "distancia_anterior_m": _num(p, "distancia_anterior_m", 10, 20000)})
    final = _num(d, "distancia_final_m", 0, 20000, required=False, default=0.0)
    return _s(d, "nome", 80), origem, destino, final, out


@bp.post("/rotas")
@login_required("ADMIN")
def rotas_create():
    c, d = ctx(), body()
    rid = _s(d, "id", 20).upper()
    if not CODE_RE.match(rid):
        raise WorldError("Identificador inválido (2 a 20 caracteres: letras, números, - ou _).")
    nome, o, de, final, paradas = _rota_fields(c, d)
    try:
        c.db.save_rota(rid, nome, o, de, final, paradas)
    except ValueError as e:
        raise WorldError(str(e), 409)
    c.world.reload_network()
    c.world.emit("CONFIG_ALTERADA", f"Rota {rid} ({nome}) cadastrada com {len(paradas)} cruzamento(s).", "SUCESSO")
    return jsonify(c.db.get_rota(rid)), 201


@bp.put("/rotas/<rid>")
@login_required("ADMIN")
def rotas_update(rid):
    c = ctx()
    if not c.db.get_rota(rid):
        raise WorldError("Rota não encontrada.", 404)
    if any(v.geo.route["id"] == rid for v in c.world.vehicles.values()):
        raise WorldError("Há um atendimento em andamento nesta rota. Aguarde o término para editá-la.", 409)
    nome, o, de, final, paradas = _rota_fields(c, body())
    c.db.save_rota(rid, nome, o, de, final, paradas, create=False)
    c.world.reload_network()
    c.world.emit("CONFIG_ALTERADA", f"Rota {rid} editada ({len(paradas)} cruzamentos).", "INFO")
    return jsonify(c.db.get_rota(rid))


@bp.delete("/rotas/<rid>")
@login_required("ADMIN")
def rotas_delete(rid):
    c = ctx()
    if not c.db.get_rota(rid):
        raise WorldError("Rota não encontrada.", 404)
    if any(v.geo.route["id"] == rid for v in c.world.vehicles.values()):
        raise WorldError("Há um atendimento em andamento nesta rota.", 409)
    res = c.db.delete_rota(rid)
    c.world.reload_network()
    c.world.emit("CONFIG_ALTERADA", f"Rota {rid} {res}.", "ALERTA")
    return jsonify({"resultado": res})


# ========================================================== atendimentos
@bp.get("/chamados")
@login_required()
def chamados_list():
    amb = session.get("ambulancia") if session["papel"] == "EQUIPE" else request.args.get("ambulancia")
    return jsonify(ctx().db.list_chamados(amb))


@bp.post("/chamados")
@login_required("ADMIN")
def chamado_create():
    c, d = ctx(), body()
    codigo = _s(d, "ambulancia", 20).strip().upper()
    local_id = str(d.get("local_id") or "").strip()
    address = str(d.get("endereco") or "").strip()
    custom_point = "lat" in d or "lon" in d or bool(address)
    if custom_point and ("lat" not in d or "lon" not in d):
        raise WorldError("Marque o ponto do chamado no mapa para calcular a rota.")
    if custom_point and not address:
        raise WorldError("Informe o endereço ou uma referência para a equipe.")
    if len(address) > 160:
        raise WorldError("O endereço deve ter no máximo 160 caracteres.")
    nivel = _s(d, "nivel", 12, required=False, default="ALTA").upper()
    cenario = _s(d, "cenario", 20, required=False, default="COM_ONDA_VERDE").upper()
    if not c.db.get_ambulancia(codigo):
        raise WorldError("Ambulância não encontrada ou inativa.", 404)
    if nivel not in ("CRITICA", "ALTA", "MEDIA") or cenario not in ("COM_ONDA_VERDE", "SEM_ONDA_VERDE"):
        raise WorldError("Prioridade ou cenário inválido.")
    if any(v.codigo == codigo for v in c.world.vehicles.values()):
        raise WorldError("A ambulância já está em atendimento.", 409)
    if c.db.query_one("SELECT 1 FROM chamados WHERE ambulancia=? AND status IN ('PENDENTE','ACEITANDO')", (codigo,)):
        raise WorldError("Esta ambulância já tem um chamado aguardando resposta.", 409)
    local = None
    if custom_point:
        local_id = "CH-" + uuid.uuid4().hex[:12].upper()
        lat, lon = _num(d, "lat", -90, 90), _num(d, "lon", -180, 180)
        c.db.save_local(local_id, address, "CHAMADO", lat, lon, georef="REAL")
        local = c.db.get_local(local_id)
    else:
        local = c.db.get_local(local_id)
        if not local or local["tipo"] == "BASE" or local["tipo"] == "CHAMADO":
            raise WorldError("Selecione um local cadastrado ou informe endereço e ponto no mapa.")
    try:
        with c.db.transaction():
            if c.db.query_one("SELECT 1 FROM chamados WHERE ambulancia=? AND status IN ('PENDENTE','ACEITANDO')", (codigo,)):
                raise WorldError("Esta ambulância já tem um chamado aguardando resposta.", 409)
            cid = c.db.create_chamado({"ambulancia": codigo, "local_id": local_id, "nivel": nivel,
                                       "cenario": cenario, "criado_por": session["usuario"]})
    except Exception:
        if custom_point:
            c.db.delete_local(local_id)
        raise
    c.world.emit("CHAMADO_ENVIADO", f"Chamado #{cid} enviado para {codigo}: {local['nome']}, prioridade {nivel.lower()}.",
                 "ALERTA" if nivel == "CRITICA" else "INFO", amb=codigo)
    return jsonify(c.db.get_chamado(cid)), 201


@bp.post("/chamados/<int:cid>/<acao>")
@login_required()
def chamado_action(cid, acao):
    c = ctx(); chamado = c.db.get_chamado(cid)
    if not chamado:
        raise WorldError("Chamado não encontrado.", 404)
    _own_or_admin(chamado["ambulancia"])
    if chamado["status"] != "PENDENTE":
        raise WorldError("Este chamado já foi respondido.", 409)
    if acao == "recusar":
        if session["papel"] != "EQUIPE":
            raise WorldError("Somente a equipe pode recusar o chamado.", 403)
        if not c.db.set_chamado_status(cid, "RECUSADO"):
            raise WorldError("Este chamado já foi respondido.", 409)
        c.world.emit("CHAMADO_RECUSADO", f"{chamado['ambulancia']} recusou o chamado #{cid} ({chamado['local_nome']}).", "ALERTA", amb=chamado["ambulancia"])
        return jsonify({"ok": True, "status": "RECUSADO"})
    if acao != "aceitar":
        raise WorldError("Ação desconhecida.", 404)
    if any(v.codigo == chamado["ambulancia"] for v in c.world.vehicles.values()):
        raise WorldError("A ambulância já está em atendimento.", 409)
    if not c.db.set_chamado_status(cid, "ACEITANDO"):
        raise WorldError("Este chamado já foi respondido.", 409)
    try:
        aid, route = c.world.start_atendimento_automatico(chamado["ambulancia"], chamado["local_id"],
            chamado["cenario"], chamado["nivel"], iniciado_por="equipe " + session["usuario"])
        c.db.set_chamado_status(cid, "ACEITO", aid, expected="ACEITANDO")
    except Exception:
        c.db.set_chamado_status(cid, "PENDENTE", expected="ACEITANDO")
        c.world.emit("ROTA_NAO_CALCULADA", f"Não foi possível calcular a rota do chamado #{cid} para {chamado['ambulancia']}.",
                     "ERRO", amb=chamado["ambulancia"])
        raise
    c.world.emit("CHAMADO_ACEITO", f"{chamado['ambulancia']} aceitou o chamado #{cid} e iniciou o deslocamento.",
                 "INFO", amb=chamado["ambulancia"], atend=aid)
    return jsonify({"ok": True, "status": "ACEITO", "id": aid, "rota_nome": route["nome"],
                    "distancia_total_m": route["distancia_total_m"], "tempo_estimado_s": route["tempo_estimado_s"]})


def _own_or_admin(codigo):
    if session["papel"] == "EQUIPE" and session["ambulancia"] != codigo:
        raise WorldError("Esta ambulância não pertence ao seu acesso.", 403)


@bp.post("/atendimentos")
@login_required()
def at_start():
    c, d = ctx(), body()
    if session["papel"] == "EQUIPE":
        raise WorldError("A equipe deve iniciar o deslocamento aceitando um chamado da central.", 403)
    if "velocidade_kmh" in d:
        raise WorldError("A velocidade do atendimento é informada pelo sensor simulado.")
    codigo = str(d.get("ambulancia", session.get("ambulancia") or "")).strip().upper()
    _own_or_admin(codigo)
    call_id = d.get("local_chamado_id")
    if not call_id:
        raise WorldError("Informe o local do chamado.")
    scenario = d.get("cenario", "COM_ONDA_VERDE")
    if session["papel"] == "EQUIPE":
        scenario = "COM_ONDA_VERDE"        # a equipe não escolhe cenário experimental
    aid, route = c.world.start_atendimento_automatico(
        codigo, call_id, scenario, d.get("nivel", "ALTA"),
        iniciado_por=("equipe " if session["papel"] == "EQUIPE" else "operador ") + session["usuario"],
        start_paused=bool(d.get("iniciar_pausado")))
    return jsonify({"id": aid, "rota_id": route["id"], "rota_nome": route["nome"],
                    "distancia_total_m": route["distancia_total_m"],
                    "tempo_estimado_s": route["tempo_estimado_s"]}), 201


@bp.post("/atendimentos/<int:aid>/destino")
@login_required()
def at_destination(aid):
    c, d = ctx(), body()
    v = _active_for(aid)
    route = c.world.choose_hospital(v.codigo, _s(d, "destino_id", 20))
    return jsonify({"ok": True, "rota_nome": route["nome"], "distancia_total_m": route["distancia_total_m"],
                    "destino": route["destino"]["nome"]})


def _active_for(aid):
    c = ctx()
    for v in c.world.vehicles.values():
        if v.atendimento_id == aid:
            _own_or_admin(v.codigo)
            return v
    at = c.db.get_atendimento(aid)
    if not at:
        raise WorldError("Atendimento não encontrado.", 404)
    raise WorldError("Este atendimento não está em andamento.", 409)


@bp.post("/atendimentos/<int:aid>/<acao>")
@login_required()
def at_action(aid, acao):
    w = ctx().world
    v = _active_for(aid)
    if acao == "pausar":
        w.pause(v.codigo)
    elif acao == "retomar":
        w.resume(v.codigo)
    elif acao == "encerrar":
        w.finish(v.codigo)
    elif acao == "parada":
        w.simulate_stop(v.codigo, body().get("duracao_s"))
    elif acao == "recalcular":
        route = w.recalculate_route(v.codigo)
        return jsonify({"ok": True, "rota_nome": route["nome"],
                        "distancia_total_m": route["distancia_total_m"],
                        "distancia_restante_m": max(0.0, route["distancia_total_m"] - v.s),
                        "destino": route["destino"]["nome"]})
    else:
        raise WorldError("Ação desconhecida.", 404)
    return jsonify({"ok": True})


@bp.get("/atendimentos")
@login_required()
def at_list():
    a = request.args
    amb = session["ambulancia"] if session["papel"] == "EQUIPE" else a.get("ambulancia")
    rows = ctx().db.list_atendimentos(ambulancia=amb, status=a.get("status"), cenario=a.get("cenario"),
                                      origem_dado=a.get("origem_dado", "SIMULACAO") or None, de=a.get("de"),
                                      ate=a.get("ate"), limit=min(a.get("limite", 200, type=int), 1000),
                                      offset=a.get("offset", 0, type=int))
    return jsonify(rows)


@bp.get("/atendimentos/<int:aid>")
@login_required()
def at_detail(aid):
    d = metrics.atendimento_detail(ctx().db, aid)
    if not d:
        raise WorldError("Atendimento não encontrado.", 404)
    _own_or_admin(d["atendimento"]["ambulancia"])
    return jsonify(d)


# ============================================================ métricas
@bp.get("/metricas/painel")
@login_required("ADMIN")
def met_dashboard():
    return jsonify(metrics.dashboard(ctx().db))


@bp.get("/metricas/comparacao")
@login_required("ADMIN")
def met_compare():
    a = request.args
    return jsonify(metrics.comparison(ctx().db, a.get("rota") or None, a.get("origem_dado") or None,
                                      a.get("experimento_id", type=int)))


@bp.post("/experimentos")
@login_required("ADMIN")
def exp_start():
    d = body()
    eid = experiments.start(ctx().db, str(d.get("rota_id", "")), d.get("repeticoes", 10), d.get("semente", 2026),
                            d.get("velocidade_kmh", C.DEFAULT_CRUISE_KMH), d.get("ambulancia"))
    ctx().world.emit("CONFIG_ALTERADA", f"Experimento #{eid} iniciado (rota {d.get('rota_id')}, "
                     f"{d.get('repeticoes', 10)} repetições).", "INFO")
    return jsonify({"id": eid}), 202


@bp.get("/experimentos")
@login_required("ADMIN")
def exp_list():
    rows = ctx().db.query("SELECT id, criado_em, rota_id, repeticoes, semente, velocidade_kmh, status, progresso, resumo_json "
                          "FROM experimentos ORDER BY id DESC LIMIT 100")
    for r in rows:
        r["resumo"] = json.loads(r.pop("resumo_json")) if r["resumo_json"] else None
    return jsonify(rows)


@bp.get("/experimentos/<int:eid>")
@login_required("ADMIN")
def exp_detail(eid):
    d = metrics.experiment_detail(ctx().db, eid)
    if not d:
        raise WorldError("Experimento não encontrado.", 404)
    return jsonify(d)


# ========================================================== relatórios
def _file(data, name, mime):
    if data is None:
        raise WorldError("Registro não encontrado.", 404)
    return Response(data, mimetype=mime, headers={"Content-Disposition": f"attachment; filename={name}"})


def _pdf(fn, name, *args):
    if not reports.HAS_PDF:
        raise WorldError("PDF indisponível: instale reportlab e matplotlib (pip install -r requirements.txt).", 501)
    return _file(fn(ctx().db, *args), name, "application/pdf")


@bp.get("/relatorios/atendimento/<int:aid>.<fmt>")
@login_required()
def rel_at(aid, fmt):
    at = ctx().db.get_atendimento(aid)
    if at:
        _own_or_admin(at["ambulancia"])
    if fmt == "csv":
        return _file(reports.atendimento_csv(ctx().db, aid), f"atendimento_{aid}.csv", "text/csv; charset=utf-8")
    if fmt == "pdf":
        return _pdf(reports.atendimento_pdf, f"atendimento_{aid}.pdf", aid)
    raise WorldError("Formato inválido (csv ou pdf).", 404)


@bp.get("/relatorios/experimento/<int:eid>.<fmt>")
@login_required("ADMIN")
def rel_exp(eid, fmt):
    if fmt == "csv":
        return _file(reports.experimento_csv(ctx().db, eid), f"experimento_{eid}.csv", "text/csv; charset=utf-8")
    if fmt == "pdf":
        return _pdf(reports.experimento_pdf, f"experimento_{eid}.pdf", eid)
    raise WorldError("Formato inválido (csv ou pdf).", 404)


@bp.get("/relatorios/geral.<fmt>")
@login_required("ADMIN")
def rel_geral(fmt):
    rota, origem = request.args.get("rota") or None, request.args.get("origem_dado") or None
    if fmt == "csv":
        return _file(reports.geral_csv(ctx().db, rota, origem), "resultados.csv", "text/csv; charset=utf-8")
    if fmt == "pdf":
        return _pdf(reports.geral_pdf, "resultados.pdf", rota, origem)
    raise WorldError("Formato inválido (csv ou pdf).", 404)
