/* Painel da ambulância: acompanhamento do atendimento e da onda verde. Não altera algoritmos nem controla semáforos. */
"use strict";
(async () => {
  const { $, $$, esc, num, dist, dur, secs, icon, tl, toast, modal, confirmBox, get, post } = OV;
  let me;
  try { me = await get("/api/auth/me"); } catch (e) { return; }
  const isAdmin = me.papel === "ADMIN";
  try { await OV.loadMapLibrary(); } catch (e) { $("#app").innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  const q = new URLSearchParams(location.search);
  let code = isAdmin ? q.get("amb") : me.ambulancia;
  const [rotas, ambs, locais] = await Promise.all([get("/api/rotas"), get("/api/ambulancias"), get("/api/locais")]);
  if (isAdmin && !code && ambs.length) code = ambs[0].codigo;
  $("#title").innerHTML = `${icon("amb", 20)} Painel da ambulância`;
  $("#logout").onclick = async () => { await post("/api/auth/logout"); location.href = "/login"; };
  if (isAdmin) { $("#backLink").classList.remove("hide"); }
  const setIdent = () => { $("#ident").textContent = code || "—"; };
  setIdent();

  let mode = null, map = null, last = null, events = [], snap = null, dismissed = null, markerKey = "", mapRouteKey = "";

  // ---------------------------------------------------------- sem atendimento: iniciar ocorrência
  function renderIdle() {
    killMap();
    if (!isAdmin) {
      $("#app").innerHTML = `<div class="amb-grid" style="grid-template-columns:minmax(0,760px);justify-content:center"><section class="card"><header><h2>${icon("bolt")} Chamados recebidos</h2></header><p class="muted">A central enviará os chamados para esta ambulância. Ao aceitar, a rota será calculada e o deslocamento começará.</p><div id="inbox" aria-live="polite"><div class="empty">Buscando chamados…</div></div></section></div>`;
      refreshInbox();
      return;
    }
    const calls = locais.filter(l => l.tipo !== "BASE");
    $("#app").innerHTML = `<div class="amb-grid" style="grid-template-columns:minmax(0,560px);justify-content:center">
      ${isAdmin ? `<section class="card"><div class="field"><label for="selAmb">Ambulância</label><select id="selAmb">${ambs.map(a => `<option ${a.codigo === code ? "selected" : ""} value="${esc(a.codigo)}">${esc(a.codigo)} — ${esc(a.nome || "")}</option>`).join("")}</select></div></section>` : ""}
      <section class="card"><header><h2>${icon("bolt")} Iniciar ocorrência — ${esc(code)}</h2></header>
        <p class="muted" style="margin-top:-6px">Ao iniciar, a central identifica sua ambulância e a onda verde passa a acompanhar o trajeto.</p>
        <div class="form-grid" style="grid-template-columns:1fr 1fr">
          <div class="field" style="grid-column:1/-1"><label for="call">Local do chamado</label><select id="call">${calls.map(l => `<option value="${esc(l.id)}">${esc(l.nome)}</option>`).join("")}</select></div>
          <div class="field" style="grid-column:1/-1"><label for="n">Gravidade</label><select id="n"><option value="CRITICA">Crítica</option><option value="ALTA" selected>Alta</option><option value="MEDIA">Média</option></select></div></div>
        <p class="muted" style="font-size:12px">A ambulância sai da base e segue ao chamado. Ao chegar, escolha entre UPA e Santa Casa de Caridade. A velocidade vem do sensor simulado.</p>
        <div id="rinfo" class="muted" style="margin:12px 0"></div><button class="btn primary" id="go" style="width:100%;padding:12px">${icon("play", 16)} Iniciar ocorrência</button></section>
      </div>`;
    let previewSeq = 0;
    const showRoute = async () => {
      const seq = ++previewSeq;
      const info = $("#rinfo"); info.textContent = "Calculando sugestão com os cruzamentos e ciclos atuais…";
      try {
        const r = await get(`/api/rotas/automatica?local_chamado=${encodeURIComponent($("#call").value)}`);
        if (seq !== previewSeq) return;
        info.innerHTML = `Sugestão: Base → chamado em ${esc(r.local_chamado_nome)} · ${dist(r.distancia_total_m)} · ETA ${dur(r.tempo_estimado_s)} · ${r.paradas.length} semáforo(s)`;
        $("#go").disabled = false;
      } catch (e) { if (seq === previewSeq) { info.textContent = e.message; $("#go").disabled = true; } }
    };
    $("#call").onchange = showRoute; showRoute();
    if ($("#selAmb")) $("#selAmb").onchange = e => { code = e.target.value; history.replaceState(null, "", "?amb=" + encodeURIComponent(code)); setIdent(); mode = null; events = []; if (snap) onState(snap); };
    $("#go").onclick = async () => { const b = $("#go"); b.disabled = true; try { const r = await post("/api/atendimentos", { ambulancia: code, local_chamado_id: $("#call").value, nivel: $("#n").value }); toast(`Atendimento iniciado · ${r.rota_nome} (${dist(r.distancia_total_m)}).`); } catch (e) { toast(e.message, "err"); } finally { b.disabled = false; } };
  }

  async function refreshInbox() {
    const box = $("#inbox"); if (!box || mode !== "idle") return;
    try {
      const calls = (await get("/api/chamados")).filter(c => c.status === "PENDENTE");
      if (!calls.length) { box.innerHTML = `<div class="empty">Nenhum chamado aguardando resposta.</div>`; return; }
      box.innerHTML = calls.map(c => `<article class="card" style="margin-top:12px;border-left:4px solid ${c.nivel === "CRITICA" ? "#dc2626" : c.nivel === "ALTA" ? "#ea580c" : "#2563eb"}"><h3>Chamado #${c.id} · ${esc(c.local_nome)}</h3><p>Prioridade: <b>${esc(c.nivel)}</b></p><p class="muted">Recebido em ${esc(c.criado_em)} · ${esc(c.cenario === "COM_ONDA_VERDE" ? "Onda verde ativa" : "Ciclo normal")}</p><div class="row"><button class="btn primary" data-call-accept="${c.id}">Aceitar e iniciar rota</button><button class="btn" data-call-decline="${c.id}">Recusar chamado</button></div></article>`).join("");
      box.querySelectorAll("[data-call-accept]").forEach(b => b.onclick = () => respondCall(b, "aceitar"));
      box.querySelectorAll("[data-call-decline]").forEach(b => b.onclick = () => respondCall(b, "recusar"));
    } catch (e) { box.innerHTML = `<div class="empty">Não foi possível atualizar os chamados. ${esc(e.message)}</div>`; }
  }
  async function respondCall(button, action) {
    button.disabled = true;
    try {
      const id = button.dataset.callAccept || button.dataset.callDecline;
      const result = await post(`/api/chamados/${id}/${action}`);
      if (action === "aceitar") toast(`Chamado aceito. Rota para ${result.rota_nome} iniciada (${dist(result.distancia_total_m)}).`);
      else toast("Chamado recusado e central notificada.");
      await refreshInbox();
    } catch (e) { toast(e.message, "err"); button.disabled = false; await refreshInbox(); }
  }

  // ---------------------------------------------------------------- atendimento ativo
  function renderActive(a) {
    killMap();
    markerKey = ""; mapRouteKey = "";
    $("#app").innerHTML = `<div class="amb-grid">
      <div style="display:grid;gap:16px;min-width:0">
        <div class="wave-hero" id="hero"><div id="heroTl"></div><div><div id="heroKick" class="muted" style="font-weight:700;letter-spacing:.06em;font-size:12px;text-transform:uppercase"></div><h2 id="heroTitle"></h2><div id="heroSub" class="muted" style="margin-top:4px"></div>
          <div class="row" style="margin-top:12px;gap:24px"><div><div class="muted" style="font-size:11px;font-weight:700">PRÓXIMO SEMÁFORO</div><div class="big" id="hNext">—</div></div><div><div class="muted" style="font-size:11px;font-weight:700">DISTÂNCIA</div><div class="big"><span id="hDist">—</span></div></div><div><div class="muted" style="font-size:11px;font-weight:700">ETA</div><div class="big"><span id="hEta">—</span></div></div></div>
          <div class="row" style="margin-top:12px" id="hChips"></div></div></div>
        <section class="card"><div class="mapbox" style="border-color:#1c3326"><div class="map" style="height:430px" id="map"></div><div class="map-badge">Mapa CARTO · conexão necessária</div>
          <div class="map-legend"><div><i style="background:#16a34a"></i>Trecho restante</div><div><i style="background:#4b5a52"></i>Trecho percorrido</div><div><i style="background:#f59e0b"></i>Sugestão do atendimento</div></div></div>
          <div class="route-bar" id="rbar"><div class="fill" id="rfill"></div></div></section>
        <section class="card"><header><h2>${icon("light")} Próximos cruzamentos</h2></header><div class="stop-list" id="stops"></div></section>
      </div>
      <div style="display:grid;gap:16px;align-content:start;min-width:0">
        ${isAdmin ? `<section class="card"><div class="field"><label>Ambulância</label><select id="selAmb">${ambs.map(x => `<option ${x.codigo === code ? "selected" : ""} value="${esc(x.codigo)}">${esc(x.codigo)} — ${esc(x.nome || "")}</option>`).join("")}</select></div></section>` : ""}
        <section class="card"><div class="row" style="justify-content:space-between"><div><div class="muted" style="font-size:12px;font-weight:700">ATENDIMENTO <span id="atn"></span></div><div id="trip" style="font-weight:700;margin-top:2px"></div><div id="routeName" class="muted" style="font-size:13px"></div></div><span class="status-pill" id="stat"></span></div>
          <div style="display:flex;align-items:baseline;gap:8px;margin:14px 0 4px"><span class="speed" id="spd">0</span><span class="muted" style="font-weight:700">km/h</span><span class="muted" style="margin-left:auto">leitura do sensor simulado</span></div>
          <div class="info-grid"><div class="info"><span>Percorrido</span><b id="iPer"></b></div><div class="info"><span>Restante</span><b id="iRes"></b></div><div class="info"><span>Tempo decorrido</span><b id="iTim"></b></div><div class="info"><span>ETA destino</span><b id="iEta"></b></div><div class="info"><span>Paradas</span><b id="iPar"></b></div><div class="info"><span>Tempo parado</span><b id="iPt"></b></div></div></section>
        <section class="card hide" id="doneBox"><button class="btn primary" id="bNew" style="width:100%;padding:12px">${icon("plus", 16)} Nova ocorrência</button></section>
        <section class="card hide" id="destPanel"><header><h2>Paciente localizado</h2></header><p class="muted">Escolha a unidade para iniciar o transporte.</p><div class="field"><label for="hospital">Destino hospitalar</label><select id="hospital">${locais.filter(l => l.tipo === "HOSPITAL").map(l => `<option value="${esc(l.id)}">${esc(l.nome)}</option>`).join("")}</select></div><button class="btn primary" id="bDestination" style="width:100%;margin-top:10px">Iniciar transporte</button></section>
        <section class="card" id="ctl"><header><h2>Deslocamento</h2></header><div class="row"><button class="btn" id="bPause">${icon("pause", 15)} <span>Pausar</span></button>
          <button class="btn" id="bReplan">Atualizar sugestão</button>
          <button class="btn" id="bStop">Parada simulada</button><button class="btn danger" id="bEnd">${icon("stop", 15)} Encerrar</button></div>
          <p class="muted" style="font-size:12px;margin:10px 0 0">A rota mais rápida é calculada sobre as ruas do OpenStreetMap; a espera de semáforo só é considerada quando o caminho passa por ele. Não há dados de bloqueios ou trânsito em tempo real.</p></section>
        <section class="card"><header><h2>${icon("list")} Acontecimentos</h2></header><div class="ev-list" id="evs" style="max-height:300px;border-color:#1c3326"></div></section>
      </div></div>`;
    map = new OV.OVMap($("#map"), { zoom: 16 }); map.setLocations(locais, snap ? snap.semaforos : []);
    const r = a.rota_dinamica || rotas.find(x => x.id === a.rota_id);
    map.setNetwork([]); map.fitRoute(r); mapRouteKey = `${a.rota_id}|${a.dist_total_m}`;
    // Marcos e ambulância na barra da rota.
    $("#rbar").insertAdjacentHTML("beforeend", `<div class="car" id="rcar">${OV.ambSVG()}</div>`);
    const act = (act, body) => post(`/api/atendimentos/${a.atendimento_id}/${act}`, body).catch(e => toast(e.message, "err"));
    $("#bPause").onclick = () => act(last && last.pausado ? "retomar" : "pausar");
    $("#bReplan").onclick = async () => { const b = $("#bReplan"); b.disabled = true; try { const r = await post(`/api/atendimentos/${a.atendimento_id}/recalcular`); toast(`Sugestão atualizada · ${dist(r.distancia_restante_m)} até ${r.destino}.`); } catch (e) { toast(e.message, "err"); } finally { b.disabled = false; } };
    $("#bDestination").onclick = async () => { const b = $("#bDestination"); b.disabled = true; try { const r = await post(`/api/atendimentos/${a.atendimento_id}/destino`, { destino_id: $("#hospital").value }); toast(`Rota definida para ${r.destino} · ${dist(r.distancia_total_m)}.`); } catch (e) { toast(e.message, "err"); } finally { b.disabled = false; } };
    $("#bEnd").onclick = async () => { if (await confirmBox("Encerrar o atendimento antes do destino?", "Encerrar")) act("encerrar"); };
    $("#bStop").onclick = () => { modal("Parada simulada", `<p class="muted">Simula uma parada (ex.: obstrução). O ETA e a onda verde são recalculados.</p><div class="field"><label>Duração (s)</label><input id="pd" type="number" min="1" max="300" value="10"></div>`, { actions: [{ label: "Cancelar" }, { label: "Simular", cls: "primary", fn: async () => { await post(`/api/atendimentos/${a.atendimento_id}/parada`, { duracao_s: +$("#pd").value }); } }] }); };
    $("#bNew").onclick = () => { dismissed = a.atendimento_id; mode = null; if (snap) onState(snap); };
    if ($("#selAmb")) $("#selAmb").onchange = e => { code = e.target.value; history.replaceState(null, "", "?amb=" + encodeURIComponent(code)); setIdent(); mode = null; events = []; if (snap) onState(snap); };
    $("#evs").innerHTML = events.slice(0, 40).map(OV.evHTML).join("");
  }
  function killMap() { if (map) { map.destroy(); map = null; } }

  function hero(a) {
    const p = a.proximo, h = $("#hero"); let cls = "", kick, title, sub, luz = p ? p.luz : "VERDE", chips = [];
    if (a.finalizado) { cls = ""; kick = a.status === "CONCLUIDO" ? "Atendimento concluído" : "Atendimento encerrado"; title = a.status === "CONCLUIDO" ? "Chegada ao destino" : "Encerrado antes do destino"; sub = `${a.ondas_cumpridas}/${a.passagens} cruzamentos com onda cumprida · ${a.paradas} parada(s)`; luz = "VERDE"; }
    else if (!a.onda_verde_ativa) { cls = ""; kick = "Onda verde desativada"; title = "Cenário SEM onda verde"; sub = "Esta corrida usa o ciclo normal dos semáforos (comparação experimental)."; }
    else if (a.aguardando_destino) { cls = "prep"; kick = "Paciente localizado"; title = "Escolha a unidade hospitalar"; sub = "A ambulância aguarda a escolha entre UPA e Santa Casa de Caridade."; luz = "VERDE"; }
    else if (a.pausado) { cls = "stop"; kick = "Deslocamento pausado"; title = "Ambulância parada"; sub = "As previsões são recalculadas assim que o deslocamento for retomado."; }
    else if (!p) { cls = "on"; kick = "Onda verde"; title = "Sem cruzamentos à frente"; sub = "Siga até o destino."; luz = "VERDE"; }
    else if (a.bloqueado_por) { cls = "stop"; kick = "Atenção"; title = `Parada em ${p.sid}: aguardando o sinal`; sub = "A ambulância respeita o semáforo; a central abre o verde assim que for seguro."; }
    else if (p.prioridade && p.luz === "VERDE") { cls = "on"; kick = "Onda verde ativa"; title = `Passagem liberada em ${p.sid}`; sub = "Prioridade concedida e sinal verde para a sua via."; }
    else if (p.preparando) { cls = "prep"; kick = "Onda verde ativa"; title = `${p.sid} se preparando para liberar`; sub = "Prioridade concedida: o cruzamento está fechando a via transversal com segurança."; }
    else if (p.prioridade) { cls = "on"; kick = "Onda verde ativa"; title = `Prioridade concedida em ${p.sid}`; sub = "O sinal está aberto para a sua via."; }
    else { cls = "on"; kick = "Onda verde ativa"; title = `Calculando janela para ${p.sid}`; sub = "O cruzamento ainda está fora do horizonte de coordenação ou seguindo o ciclo normal."; }
    h.className = "wave-hero " + cls; $("#heroKick").textContent = kick; $("#heroTitle").textContent = title; $("#heroSub").textContent = sub;
    const tlHTML = tl(luz, p ? p.sid : "", true); if (last_tl !== tlHTML) { last_tl = tlHTML; $("#heroTl").innerHTML = tlHTML; }
    $("#hNext").textContent = p ? p.sid : "—"; $("#hDist").innerHTML = p ? `${num(p.dist_m, 0)}<span class="unit">m</span>` : "—"; $("#hEta").innerHTML = p && p.eta_s != null ? `${num(p.eta_s, 0)}<span class="unit">s</span>` : "—";
    chips.push(`<span class="chip ${a.onda_verde_ativa && !a.finalizado ? "green" : ""}">Onda verde: ${a.onda_verde_ativa && !a.finalizado ? "ATIVA" : "inativa"}</span>`);
    if (p && !a.finalizado) chips.push(`<span class="chip ${p.prioridade ? "green" : ""}">Prioridade: ${p.prioridade ? "concedida" : "não concedida"}</span>`, `<span class="chip ${p.preparando ? "amber" : ""}">Preparando: ${p.preparando ? "sim" : "não"}</span>`, `<span class="chip">Sinal: ${OV.LIGHT_PT[p.luz]}</span>`);
    $("#hChips").innerHTML = chips.join("");
  }
  let last_tl = "";

  function update(a) {
    last = a; const st = $("#stat"); st.textContent = OV.STATUS[a.status].toUpperCase(); st.className = "status-pill " + a.status;
    $("#atn").textContent = OV.atNum(a.atendimento_id); $("#trip").textContent = a.aguardando_destino ? `${a.origem} → chamado em ${a.local_chamado} · aguardando escolha do hospital` : `${a.origem} → chamado em ${a.local_chamado} → ${a.destino}`; $("#routeName").textContent = `${a.rota_nome} · emergência ${a.nivel.toLowerCase()} · ${OV.CEN[a.cenario]}`;
    $("#spd").textContent = num(a.v_kmh, 0);
    $("#iPer").textContent = dist(a.dist_percorrida_m); $("#iRes").textContent = dist(a.dist_restante_m); $("#iTim").textContent = dur(a.tempo_decorrido_s);
    $("#iEta").textContent = a.eta_destino_s == null ? (a.pausado ? "pausado" : "—") : dur(a.eta_destino_s); $("#iPar").textContent = a.paradas; $("#iPt").textContent = num(a.tempo_parado_s, 0) + " s";
    $("#bPause span").textContent = a.pausado ? "Continuar" : "Pausar"; $("#ctl").classList.toggle("hide", a.finalizado); $("#doneBox").classList.toggle("hide", !a.finalizado);
    $("#destPanel").classList.toggle("hide", !a.aguardando_destino);
    $("#bReplan").classList.toggle("hide", a.aguardando_destino);
    hero(a);
    // barra de rota
    $("#rfill").style.width = (100 * a.dist_percorrida_m / a.dist_total_m) + "%"; $("#rcar").style.left = (100 * a.dist_percorrida_m / a.dist_total_m) + "%";
    const mk = a.semaforos.map(s => s.sid).join(",") + `|${a.dist_total_m}`;
    if (mk !== markerKey) {
      $$(".stop[data-s]", $("#rbar")).forEach(el => el.remove());
      $("#rcar").insertAdjacentHTML("beforebegin", a.semaforos.map(s => `<div class="stop" data-s="${esc(s.sid)}" style="left:${100 * (s.dist_m + a.dist_percorrida_m) / a.dist_total_m}%"><span>${esc(s.sid)}</span></div>`).join(""));
      markerKey = mk;
    }
    a.semaforos.forEach(s => { const el = $(`.stop[data-s="${s.sid}"]`); if (el) el.style.background = s.passou ? "#4b5a52" : OV.LC[s.luz]; });
    // lista de cruzamentos
    const nextSid = a.proximo && a.proximo.sid;
    const html = a.semaforos.map(s => `<div class="stop-item ${s.passou ? "passed" : s.sid === nextSid ? "next" : ""}">${tl(s.passou ? "VERDE" : s.luz, "")}
      <div><b>${esc(s.sid)}</b> <span class="muted" style="font-size:12.5px">via ${s.via === "PRINCIPAL" ? "principal" : "transversal"}</span><div class="muted" style="font-size:12.5px">${s.passou ? "passou" : `${dist(s.dist_m)} · ETA ${s.eta_s == null ? "—" : secs(s.eta_s)}`}</div></div>
      <div style="text-align:right">${s.passou ? '<span class="chip">passado</span>' : s.preparando ? '<span class="chip amber">preparando</span>' : s.prioridade ? '<span class="chip green">prioridade</span>' : `<span class="chip">${OV.LIGHT_PT[s.luz]}</span>`}${s.passou ? "" : `<div class="muted" style="font-size:11.5px;margin-top:3px">muda em ${num(s.proxima_mudanca_s, 0)} s</div>`}</div></div>`).join("");
    if (update.h !== html) { update.h = html; $("#stops").innerHTML = html; }
    // mapa
    map.updateSemaforos(snap.semaforos); map.updateAmbulancias([a], a.codigo);
    const routeKey = `${a.rota_id}|${a.dist_total_m}`;
    if (routeKey !== mapRouteKey) { map.fitRoute(a.rota_dinamica || rotas.find(x => x.id === a.rota_id)); mapRouteKey = routeKey; }
    if (!map.containsPoint(a.lat, a.lon)) map.panTo(a.lat, a.lon);
  }

  function onState(s) {
    snap = s;
    const a = s.ambulancias.filter(x => x.codigo === code && !(x.finalizado && x.atendimento_id === dismissed)).sort((x, y) => (x.finalizado ? 1 : 0) - (y.finalizado ? 1 : 0))[0];
    const m = a ? "active:" + a.atendimento_id : "idle";
    if (m !== mode) { mode = m; last_tl = ""; update.h = ""; if (a) renderActive(a); else renderIdle(); }
    if (a) update(a);
    else if (!isAdmin) refreshInbox();
  }
  function onEvent(ev) {
    if (ev.ambulancia !== code && !(isAdmin && ev.ambulancia === code)) return;
    events.unshift(ev); events.length = Math.min(events.length, 60);
    const box = $("#evs"); if (box) { box.insertAdjacentHTML("afterbegin", OV.evHTML(ev)); while (box.children.length > 40) box.lastChild.remove(); }
  }
  OV.connect({ onState, onEvent });
})();
