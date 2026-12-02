/* Central de monitoramento: shell (navegação, SSE) + tela principal. */
"use strict";
(() => {
  const { $, $$, esc, num, dist, dur, secs, icon, tl, toast, modal, confirmBox, get, post } = OV;
  const APP = { me: null, snap: null, rotas: [], locais: [], ambs: [], sems: [], events: [], view: null, viewName: null };
  OV.APP = APP;

  const evHTML = OV.evHTML;

  // ---------------------------------------------------------------- shell
  const NAV = [
    ["central", "Central de monitoramento", "map"], ["ambulancia", "Painel da ambulância", "amb"], ["ambulancias", "Ambulâncias", "users"],
    ["rotas", "Rotas e semáforos", "route"], ["historico", "Histórico de atendimentos", "list"], ["resultados", "Resultados e estatísticas", "chart"]];
  function buildNav() {
    $("#nav").innerHTML = NAV.map(([id, label, ic]) => id === "ambulancia"
      ? `<a href="/ambulancia" data-id="${id}">${icon(ic)}<span>${label}</span></a>`
      : `<a href="#${id}" data-id="${id}">${icon(ic)}<span>${label}</span></a>`).join("");
    $("#burger").innerHTML = icon("menu", 22);
    const toggle = open => {
      $("#side").classList.toggle("open", open); $("#sideBg").classList.toggle("on", open);
      $("#burger").setAttribute("aria-expanded", String(open));
      $("#burger").setAttribute("aria-label", open ? "Fechar menu" : "Abrir menu");
      if (!open && $("#side").contains(document.activeElement) && $("#burger").getClientRects().length) $("#burger").focus();
    };
    $("#burger").onclick = () => toggle(!$("#side").classList.contains("open"));
    $("#sideBg").onclick = () => toggle(false);
    document.addEventListener("keydown", e => { if (e.key === "Escape") toggle(false); });
  }
  async function route() {
    const name = (location.hash || "#central").slice(1).split("?")[0];
    const v = OV.views[name] ? name : "central";
    if (APP.view && APP.view.unmount) APP.view.unmount();
    APP.viewName = v; APP.view = OV.views[v];
    $$("#nav a").forEach(a => {
      const active = a.dataset.id === v; a.classList.toggle("active", active);
      if (active) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
    });
    $("#side").classList.remove("open"); $("#sideBg").classList.remove("on");
    $("#burger").setAttribute("aria-expanded", "false"); $("#burger").setAttribute("aria-label", "Abrir menu");
    const root = $("#view"); root.innerHTML = "";
    try { await APP.view.mount(root, APP); } catch (e) { root.innerHTML = `<div class="empty">Falha ao abrir a tela: ${esc(e.message)}</div>`; }
    if (APP.snap && APP.view.update) APP.view.update(APP.snap);
    const heading = root.querySelector("h1");
    if (heading) { heading.setAttribute("tabindex", "-1"); heading.focus(); }
    window.scrollTo(0, 0);
  }
  async function loadRefs() {
    [APP.rotas, APP.locais, APP.ambs, APP.sems] = await Promise.all([get("/api/rotas"), get("/api/locais"), get("/api/ambulancias"), get("/api/semaforos")]);
  }
  OV.reloadRefs = loadRefs;

  function onState(s) {
    APP.snap = s;
    if (APP.view && APP.view.update) APP.view.update(s);
  }
  function onEvent(ev) {
    APP.events.unshift(ev); if (APP.events.length > 400) APP.events.length = 400;
    if (APP.view && APP.view.onEvent) APP.view.onEvent(ev);
  }

  function passwordModal() {
    modal("Alterar senha do administrador", `<div class="form-grid" style="grid-template-columns:1fr"><div class="field"><label for="pwA">Senha atual</label><input id="pwA" type="password" autocomplete="current-password"></div>
      <div class="field"><label for="pwN">Nova senha (mínimo 10 caracteres)</label><input id="pwN" type="password" autocomplete="new-password"></div><div class="field"><label for="pwC">Confirmar nova senha</label><input id="pwC" type="password" autocomplete="new-password"></div></div>`,
      { actions: [{ label: "Cancelar" }, { label: "Salvar", cls: "primary", fn: async () => {
        if ($("#pwN").value !== $("#pwC").value) throw new Error("A confirmação não confere com a nova senha.");
        await post("/api/auth/senha", { atual: $("#pwA").value, nova: $("#pwN").value }); toast("Senha alterada."); } }] });
    setTimeout(() => $("#pwA") && $("#pwA").focus(), 50);
  }

  async function init() {
    try { APP.me = await get("/api/auth/me"); } catch (e) { return; }
    if (APP.me.papel !== "ADMIN") { location.href = "/ambulancia"; return; }
    try { await OV.loadMapLibrary(); } catch (e) { $("#view").innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
    $("#who").textContent = APP.me.nome; buildNav();
    $("#chpass").onclick = e => { e.preventDefault(); passwordModal(); };
    $("#logout").onclick = async e => { e.preventDefault(); await post("/api/auth/logout"); location.href = "/login"; };
    await loadRefs();
    window.addEventListener("hashchange", route);
    OV.connect({ onState, onEvent });
    route();
  }

  // ================================================================ TELA CENTRAL
  const C = { map: null, sel: null, cards: {}, lastKey: {}, filters: {}, evList: [], hideCycle: false, routeFocusKey: "" };
  OV.views.central = {
    async mount(root) {
      C.cards = {}; C.lastKey = {}; C.sel = null; C.evList = []; C.hideCycle = false; C.filters = {};
      root.innerHTML = `
      <div class="page-head"><div><h1>Central de monitoramento</h1><p>Semáforos, ambulâncias e eventos em tempo real — o backend é a fonte da verdade.</p></div>
        <div class="row"><span class="muted">Velocidade da simulação</span><div class="tabs" id="fator"></div></div></div>
      <div class="grid kpis" id="kpis"></div>
      <div class="grid central">
        <section class="card"><header><h2>${icon("map")} Mapa da rede</h2><span class="chip" id="mapinfo">carregando…</span></header>
          <div class="mapbox"><div class="map tall" id="map"></div><div class="map-badge">Mapa CARTO · conexão necessária</div>
          <div class="map-legend"><div><i style="background:#16a34a"></i>Trecho restante</div><div><i style="background:#4b5a52"></i>Trecho percorrido</div><div><i style="background:#f59e0b"></i>Sugestão do atendimento</div></div></div></section>
        <div class="side-stack">
          <section class="card" id="newAt"><header><h2>${icon("bolt")} Enviar chamado à ambulância</h2></header>
            <div class="form-grid" style="grid-template-columns:1fr 1fr">
              <div class="field" style="grid-column:1/-1"><label for="fAmb">Ambulância</label><select id="fAmb"></select></div>
              <div class="field" style="grid-column:1/-1"><label for="fCallMode">Local do chamado</label><select id="fCallMode"><option value="cadastrado">Local cadastrado</option><option value="livre">Endereço e ponto no mapa</option></select></div>
              <div class="field" id="savedCallField" style="grid-column:1/-1"><label for="fCall">Local cadastrado</label><select id="fCall"></select></div>
              <div id="freeCallFields" class="form-grid hide" style="grid-column:1/-1;grid-template-columns:1fr">
                <div class="field"><label for="fAddress">Endereço ou referência para a equipe</label><input id="fAddress" maxlength="160" placeholder="Ex.: Rua das Flores, 120, Centro"></div>
                <button class="btn" type="button" id="pickCallPoint">Marcar local do chamado no mapa</button>
                <div id="callPointStatus" class="muted" role="status" aria-live="polite">Nenhum ponto marcado.</div>
                <p class="muted" style="font-size:12px;margin:0">O endereço será enviado como referência. Marque o ponto correspondente no mapa; as coordenadas do pin serão usadas para calcular a rota.</p>
              </div>
              <div class="field"><label for="fNivel">Emergência</label><select id="fNivel"><option value="CRITICA">Crítica</option><option value="ALTA" selected>Alta</option><option value="MEDIA">Média</option></select></div>
              <div class="field"><label for="fCen">Cenário</label><select id="fCen"><option value="COM_ONDA_VERDE">COM onda verde</option><option value="SEM_ONDA_VERDE">SEM onda verde</option></select></div>
            </div>
            <div id="rotaInfo" class="muted" role="status" aria-live="polite" aria-atomic="true" style="margin:10px 0;font-size:13px"></div>
            <button class="btn primary" id="btnStart" style="width:100%">${icon("bolt", 16)} Enviar chamado</button><div id="dispatchList" class="ev-list" aria-live="polite" style="margin-top:12px"></div></section>
          <section class="card"><header><h2>${icon("amb")} Atendimentos em andamento</h2><span class="chip" id="atCount">0</span></header><div id="atList"></div></section>
        </div>
      </div>
      <section class="card"><header><h2>${icon("light")} Semáforos</h2><span class="chip" id="semCount"></span></header><div class="grid sems" id="sems"></div></section>
      <section class="card events"><header><h2>${icon("list")} Eventos em tempo real</h2><span class="chip" id="evCount"></span></header>
        <div class="row" style="margin-bottom:10px"><div class="seg" id="evMode" role="group" aria-label="Quais acontecimentos exibir"><button data-m="all" class="on" aria-pressed="true">Todos os acontecimentos</button><button data-m="rel" aria-pressed="false">Somente relevantes</button></div>
          <span class="muted" style="font-size:12.5px">“Todos” inclui cada mudança de fase dos semáforos; “relevantes” oculta o ciclo normal (sem ambulância).</span></div>
        <div class="filters" id="evFilters">
          <select id="eTipo" aria-label="Filtrar por tipo de evento"><option value="">Todos os tipos</option></select><select id="eSem" aria-label="Filtrar por semáforo"><option value="">Todos os semáforos</option></select>
          <select id="eAmb" aria-label="Filtrar por ambulância"><option value="">Todas as ambulâncias</option></select>
          <select id="eSev" aria-label="Filtrar por severidade"><option value="">Toda severidade</option><option value="ALERTA,ERRO">Alertas e erros</option><option>INFO</option><option>SUCESSO</option><option>ALERTA</option><option>ERRO</option></select>
          <input id="eDe" type="datetime-local" title="De" aria-label="De"><input id="eAte" type="datetime-local" title="Até" aria-label="Até">
          <button class="btn sm" id="eClear">Limpar filtros</button></div>
        <div class="ev-list" id="evList" role="region" aria-label="Eventos registrados" aria-live="off"></div>
        <div id="evAnnounce" class="visually-hidden" aria-live="polite" aria-atomic="true"></div></section>`;
      // mapa
      C.map = new OV.OVMap($("#map"));
      C.map.setNetwork([]); C.map.setLocations(APP.locais, APP.sems);
      $("#mapinfo").textContent = `${APP.sems.length} cruzamento(s) · sugestões calculadas sob demanda`;
      // fator
      $("#fator").innerHTML = [0.5, 1, 2, 5, 10].map(f => `<button data-f="${f}">${f}x</button>`).join("");
      $("#fator").onclick = async e => { const b = e.target.closest("button"); if (!b) return; try { await post("/api/simulacao/fator", { fator: +b.dataset.f }); } catch (x) { toast(x.message, "err"); } };
      const filterAlerts = e => {
        const card = e.target.closest("[data-alert]");
        if (!card || e.type === "keydown" && !["Enter", " "].includes(e.key)) return;
        if (e.type === "keydown") e.preventDefault();
        $("#eSev").value = "ALERTA,ERRO"; $("#eSev").dispatchEvent(new Event("change"));
        $("#evList").scrollIntoView({ behavior: "smooth", block: "center" });
      };
      $("#kpis").addEventListener("click", filterAlerts); $("#kpis").addEventListener("keydown", filterAlerts);
      setupForm(); setupEvents();
      await loadEvents();
    },
    unmount() { if (C.map) { C.map.destroy(); C.map = null; } },
    update(s) {
      const c = s.contagens, k = (cls, l, v, sub, ic) => `<div class="card kpi ${cls}"><div class="l">${icon(ic, 15)} ${l}</div><div class="v">${v}</div><div class="s">${sub}</div></div>`;
      const key = JSON.stringify(c) + s.modo; if (C.lastKey.kpi !== key) { C.lastKey.kpi = key;
        $("#kpis").innerHTML = k("", "Ambulâncias cadastradas", c.ambulancias, "no cadastro", "users") + k(c.em_atendimento ? "red" : "", "Em atendimento", c.em_atendimento, "ocorrências ativas", "amb")
          + k("", "Semáforos", c.semaforos, "cruzamentos na rede", "light") + k(c.semaforos_prioridade ? "green" : "", "Prioridade ativa", c.semaforos_prioridade, "semáforos com onda verde", "bolt")
          + k("", "Eventos registrados", num(c.eventos, 0), "desde a instalação", "list")
          + `<div class="card kpi click ${c.alertas ? "red" : ""}" data-alert="1" title="Clique para filtrar os alertas e erros" aria-label="Filtrar eventos de alerta e erro" role="button" tabindex="0"><div class="l">${icon("alert", 15)} Alertas</div><div class="v">${num(c.alertas, 0)}</div><div class="s">alertas e erros desde a inicialização</div></div>`
          + `<div class="card kpi"><div class="l">${icon("flag", 15)} Estado geral</div><div class="v" style="font-size:20px"><span class="state-badge ${s.modo}"><i class="dot"></i>${s.modo === "EMERGENCIA" ? "EMERGÊNCIA" : "NORMAL"}</span></div><div class="s">${s.modo === "EMERGENCIA" ? "prioridade em andamento" : "ciclo normal em todos os cruzamentos"}</div></div>`; }
      $$("#fator button").forEach(b => b.classList.toggle("on", +b.dataset.f === s.fator));
      const live = s.ambulancias.filter(a => !a.finalizado);
      C.map.updateSemaforos(s.semaforos); C.map.updateAmbulancias(s.ambulancias, C.sel);
      renderAtendimentos(s, live); renderSems(s); refreshFormState(live); C.refreshCalls && C.refreshCalls();
    },
    onEvent(ev) {
      if (!matches(ev)) return;
      C.evList.unshift(ev); C.evList.length = Math.min(C.evList.length, 500); renderEvents(true);
      $("#evAnnounce").textContent = `${OV.EVT[ev.tipo] || ev.tipo}. Severidade ${ev.severidade}. ${ev.descricao}`;
    },
  };

  // ---- formulário de novo atendimento
  function setupForm() {
    const calls = APP.locais.filter(l => l.tipo !== "BASE" && l.tipo !== "CHAMADO");
    $("#fCall").innerHTML = calls.map(l => `<option value="${esc(l.id)}">${esc(l.nome)}</option>`).join("") || `<option value="">Cadastre um local para chamados</option>`;
    C.callPoint = null;
    const customMode = () => $("#fCallMode").value === "livre";
    const updateButton = () => { $("#btnStart").disabled = !APP.ambs.length || (customMode()
      ? !(C.callPoint && $("#fAddress").value.trim()) : !$("#fCall").value); };
    const showRota = async () => {
      const info = $("#rotaInfo");
      if (customMode()) {
        info.textContent = C.callPoint ? "Ponto marcado. A rota rápida será calculada quando a equipe aceitar o chamado." : "Digite o endereço e marque o ponto do chamado no mapa.";
      } else {
        info.textContent = $("#fCall").value ? "A rota rápida será calculada quando a equipe aceitar o chamado." : "Cadastre um local para chamados.";
      }
      updateButton();
    };
    $("#fCallMode").onchange = () => {
      const free = customMode(); $("#savedCallField").classList.toggle("hide", free); $("#freeCallFields").classList.toggle("hide", !free); showRota();
    };
    $("#fAddress").oninput = updateButton;
    $("#pickCallPoint").onclick = async () => {
      const point = await OV.pickOnMap(C.callPoint?.lat, C.callPoint?.lon);
      if (!point) return;
      C.callPoint = point; $("#callPointStatus").textContent = `Ponto selecionado: ${point.lat.toFixed(6)}, ${point.lon.toFixed(6)}`; showRota();
    };
    C.refreshCalls = async () => {
      try {
        const rows = await get("/api/chamados");
        const recent = rows.slice(0, 5);
        $("#dispatchList").innerHTML = recent.length ? `<h3>Chamados recentes</h3>` + recent.map(x =>
          `<div class="ev"><b>${esc(x.ambulancia)} · ${esc(x.local_nome)}</b><div class="muted">${esc(x.nivel)} · ${esc(x.criado_em)} · ${esc(({PENDENTE:"aguardando resposta",ACEITANDO:"iniciando rota",ACEITO:"aceito",RECUSADO:"recusado"})[x.status] || x.status)}</div></div>`).join("") : "";
      } catch (_) { }
    };
    C.refreshCalls();
    $("#fCall").onchange = showRota; showRota();
    $("#btnStart").onclick = async () => {
      const b = $("#btnStart"); b.disabled = true;
      try {
        const payload = { ambulancia: $("#fAmb").value, nivel: $("#fNivel").value, cenario: $("#fCen").value };
        if (customMode()) Object.assign(payload, { endereco: $("#fAddress").value.trim(), lat: C.callPoint.lat, lon: C.callPoint.lon });
        else payload.local_id = $("#fCall").value;
        const r = await post("/api/chamados", payload);
        toast(`Chamado #${r.id} enviado para ${r.ambulancia}. A rota será calculada no aceite.`);
        C.sel = $("#fAmb").value; C.refreshCalls();
      } catch (e) { toast(e.message, "err"); } finally { updateButton(); }
    };
  }
  function refreshFormState(live) {
    const busy = new Set(live.map(a => a.codigo)), sel = $("#fAmb"); if (document.activeElement === sel) return;
    const key = APP.ambs.map(a => a.codigo + busy.has(a.codigo)).join();
    if (C.lastKey.amb === key) return; C.lastKey.amb = key; const cur = sel.value;
    sel.innerHTML = APP.ambs.map(a => `<option value="${esc(a.codigo)}" ${busy.has(a.codigo) ? "disabled" : ""}>${esc(a.codigo)} — ${esc(a.nome || "")}${busy.has(a.codigo) ? " (em atendimento)" : ""}</option>`).join("") || `<option value="">Cadastre uma ambulância</option>`;
    if (cur && !busy.has(cur) && APP.ambs.some(a => a.codigo === cur)) sel.value = cur;
    $("#btnStart").disabled = !APP.ambs.length || ($("#fCallMode").value === "livre"
      ? !(C.callPoint && $("#fAddress").value.trim()) : !$("#fCall").value);
  }

  // ---- atendimentos ativos (cartões persistentes: não recriam os controles a cada atualização)
  function renderAtendimentos(s, live) {
    $("#atCount").textContent = live.length; const box = $("#atList");
    if (!live.length && !Object.keys(C.cards).length) { if (!box.firstChild) box.innerHTML = `<div class="empty">Nenhum atendimento em andamento.<br>Inicie um acima para ver a onda verde funcionando.</div>`; }
    if (live.length && box.querySelector(".empty")) box.innerHTML = "";
    live.forEach(a => {
      let el = C.cards[a.codigo];
      if (!el) {
        el = C.cards[a.codigo] = document.createElement("div"); el.className = "atend"; el.dataset.amb = a.codigo;
        el.innerHTML = `<div class="head"><div><b>${esc(a.codigo)}</b> <span class="muted">${OV.atNum(a.atendimento_id)}</span></div><div class="row" style="gap:6px"><span class="chip" data-f="status"></span><span class="chip" data-f="cen"></span></div></div>
          <div class="muted" style="font-size:12.5px" data-f="trip"></div>
          <div class="mini"><div><b data-f="v">0</b><span>km/h · sensor simulado</span></div><div><b data-f="rest">0</b><span>restante</span></div><div><b data-f="eta">—</b><span>ETA destino</span></div><div><b data-f="par">0</b><span>paradas</span></div></div>
          <div data-f="prox" style="font-size:13px"></div><div class="progress"><i data-f="bar" style="width:0"></i></div>
          <div class="row"><button class="btn sm" data-a="pausar">${icon("pause", 14)} <span>Pausar</span></button><button class="btn sm" data-a="recalcular">Atualizar sugestão</button><button class="btn sm" data-a="parada">Parada simulada</button></div>
          <div data-f="destChoice" class="hide"><div class="field"><label>Escolha a unidade de destino</label><select data-f="hospital">${APP.locais.filter(l => l.tipo === "HOSPITAL").map(l => `<option value="${esc(l.id)}">${esc(l.nome)}</option>`).join("")}</select></div><button class="btn sm primary" data-a="destino" style="margin-top:6px">Iniciar transporte</button></div>
          <div class="muted" style="font-size:12px">Sugestão calculada com os cruzamentos cadastrados. Atualize após receber informação de mudança; a simulação não recebe alertas automáticos de trânsito ou bloqueios.</div>
          <div class="row"><a class="btn sm" href="/ambulancia?amb=${encodeURIComponent(a.codigo)}" target="_blank" rel="noopener">${icon("eye", 14)} Painel da ambulância</a><button class="btn sm danger" data-a="encerrar">${icon("stop", 14)} Encerrar</button></div>`;
        el.addEventListener("click", e => { const b = e.target.closest("[data-a]"); if (b) return act(el, b.dataset.a); C.sel = a.codigo; C.map.updateAmbulancias(APP.snap.ambulancias, C.sel); C.map.fitRoute(C.map.net[a.rota_id] || a.rota_dinamica); C.routeFocusKey = `${a.rota_id}|${a.dist_total_m}`; });
        box.appendChild(el);
      }
      const f = n => el.querySelector(`[data-f="${n}"]`); el.classList.toggle("sel", C.sel === a.codigo);
      f("status").textContent = a.aguardando_destino ? "Escolher destino" : OV.STATUS[a.status]; f("status").className = "chip " + (a.aguardando_destino || a.pausado ? "amber" : "green");
      f("cen").textContent = a.cenario === "COM_ONDA_VERDE" ? "COM onda" : "SEM onda"; f("cen").className = "chip " + (a.cenario === "COM_ONDA_VERDE" ? "green" : "gray");
      f("v").textContent = num(a.v_kmh, 0); f("rest").textContent = dist(a.dist_restante_m); f("eta").textContent = a.eta_destino_s == null ? "—" : dur(a.eta_destino_s); f("par").textContent = a.paradas;
      f("trip").textContent = a.aguardando_destino ? `${a.origem} → chamado em ${a.local_chamado} · aguardando escolha do hospital` : `${a.origem} → chamado em ${a.local_chamado} → ${a.destino}`;
      f("destChoice").classList.toggle("hide", !a.aguardando_destino);
      el.querySelector('[data-a="recalcular"]').classList.toggle("hide", a.aguardando_destino);
      const routeKey = `${a.rota_id}|${a.dist_total_m}`;
      if (C.sel === a.codigo && C.routeFocusKey !== routeKey) { C.map.fitRoute(C.map.net[a.rota_id] || a.rota_dinamica); C.routeFocusKey = routeKey; }
      f("bar").style.width = (100 * a.dist_percorrida_m / a.dist_total_m) + "%";
      const p = a.proximo; f("prox").innerHTML = p ? `Próximo: <b>${esc(p.sid)}</b> em ${dist(p.dist_m)} · ETA ${p.eta_s == null ? "—" : secs(p.eta_s)} · <span class="chip ${p.luz === "VERDE" ? "green" : p.luz === "AMARELO" ? "amber" : "red"}">${OV.LIGHT_PT[p.luz]}</span>${p.preparando ? ' <span class="chip amber">preparando</span>' : p.prioridade ? ' <span class="chip green">prioridade</span>' : ""}` : "Sem cruzamentos à frente.";
      el.querySelector('[data-a="pausar"] span').textContent = a.pausado ? "Continuar" : "Pausar";
    });
    Object.keys(C.cards).forEach(c => { if (!live.find(a => a.codigo === c)) { C.cards[c].remove(); delete C.cards[c]; if (C.sel === c) C.sel = null; } });
    if (!live.length && !box.querySelector(".empty") && !box.children.length) box.innerHTML = `<div class="empty">Nenhum atendimento em andamento.</div>`;
  }
  async function act(el, a) {
    const code = el.dataset.amb, s = (APP.snap.ambulancias.find(x => x.codigo === code) || {}), id = s.atendimento_id, u = `/api/atendimentos/${id}/`;
    try {
      if (a === "pausar") await post(u + (s.pausado ? "retomar" : "pausar"));
      else if (a === "destino") { const hospital = el.querySelector('[data-f="hospital"]').value; const r = await post(u + "destino", { destino_id: hospital }); toast(`Rota definida para ${r.destino} · ${dist(r.distancia_total_m)}.`); }
      else if (a === "recalcular") { const r = await post(u + "recalcular"); toast(`Sugestão atualizada · ${dist(r.distancia_restante_m)} até ${r.destino}.`); }
      else if (a === "encerrar") { if (await confirmBox(`Encerrar o atendimento de ${code} antes do destino? Ele será registrado como interrompido.`, "Encerrar")) await post(u + "encerrar"); }
      else if (a === "parada") { modal("Parada simulada", `<p class="muted">A ambulância freia, fica parada pelo tempo informado e depois retoma (ex.: obstrução na via). O ETA é recalculado.</p><div class="field"><label>Duração (s)</label><input id="pd" type="number" min="1" max="300" value="15"></div>`, { actions: [{ label: "Cancelar" }, { label: "Simular parada", cls: "primary", fn: async () => { await post(u + "parada", { duracao_s: +$("#pd").value }); } }] }); setTimeout(() => $("#pd") && $("#pd").focus(), 50); }
    } catch (e) { toast(e.message, "err"); }
  }

  // ---- cartões de semáforos
  function renderSems(s) {
    const html = s.semaforos.map(x => `<div class="sem ${x.situacao}"><div class="lights">${tl(x.luz_principal, "PRINC.")}${tl(x.luz_transversal, "TRANSV.")}</div>
      <div><h3><span>${esc(x.id)}</span><span class="chip ${x.situacao === "PRIORIDADE" ? "green" : x.situacao === "PREPARANDO" ? "amber" : "gray"}">${x.situacao === "NORMAL" ? "Normal" : x.situacao === "PRIORIDADE" ? "Prioridade" : "Preparando"}</span></h3>
      <dl><dt>Fase</dt><dd>${esc(OV.FASE[x.fase])}</dd><dt>Via liberada</dt><dd>${x.via_liberada === "PRINCIPAL" ? esc(x.via_principal) : x.via_liberada === "TRANSVERSAL" ? esc(x.via_transversal) : "nenhuma (todos vermelhos)"}</dd>
      <dt>Próx. mudança</dt><dd>${num(x.proxima_mudanca_s, 0)} s</dd><dt>ETA ambulância</dt><dd>${x.eta_ambulancia_s == null ? "—" : secs(x.eta_ambulancia_s) + " (" + esc(x.ambulancia_eta) + ")"}</dd></dl></div></div>`).join("");
    if (C.lastKey.sems !== html) { C.lastKey.sems = html; $("#sems").innerHTML = html; }
    $("#semCount").textContent = `${s.semaforos.filter(x => x.situacao !== "NORMAL").length} com prioridade · ${s.semaforos.length} no total`;
  }

  // ---- eventos com filtros
  function setupEvents() {
    OV.get("/api/eventos?limite=1").then(r => { $("#eTipo").innerHTML += r.tipos.map(t => `<option value="${t}">${esc(OV.EVT[t] || t)}</option>`).join(""); });
    $("#eSem").innerHTML += (APP.snap ? APP.snap.semaforos.map(s => s.id) : []).map(i => `<option>${esc(i)}</option>`).join("");
    OV.get("/api/semaforos").then(l => { $("#eSem").innerHTML = `<option value="">Todos os semáforos</option>` + l.map(s => `<option>${esc(s.id)}</option>`).join(""); });
    $("#eAmb").innerHTML += APP.ambs.map(a => `<option>${esc(a.codigo)}</option>`).join("");
    const rd = () => { C.filters = { tipo: $("#eTipo").value, semaforo: $("#eSem").value, ambulancia: $("#eAmb").value, severidade: $("#eSev").value, de: $("#eDe").value, ate: $("#eAte").value }; loadEvents(); };
    const setMode = m => { C.hideCycle = m === "rel"; $$("#evMode button").forEach(b => { const selected = b.dataset.m === m; b.classList.toggle("on", selected); b.setAttribute("aria-pressed", String(selected)); }); };
    $$("#evMode button").forEach(b => b.onclick = () => { setMode(b.dataset.m); loadEvents(); });
    $$("#evFilters select, #evFilters input").forEach(i => i.onchange = rd);
    $("#eClear").onclick = () => { $$("#evFilters select").forEach(s => s.value = ""); $$("#evFilters input[type=datetime-local]").forEach(i => i.value = ""); setMode("all"); rd(); };
    C.filters = {};
  }
  const isCycle = ev => /^SEMAFORO_/.test(ev.tipo) && !ev.atendimento_id;
  function matches(ev) {
    const f = C.filters;
    if (f.tipo && ev.tipo !== f.tipo) return false; if (f.semaforo && ev.semaforo_id !== f.semaforo) return false;
    if (f.ambulancia && ev.ambulancia !== f.ambulancia) return false; if (f.severidade && ev.severidade !== f.severidade) return false;
    if (f.ate && new Date(f.ate) < new Date()) return false;
    if (C.hideCycle && !f.tipo && isCycle(ev)) return false; return true;
  }
  async function loadEvents() {
    const q = new URLSearchParams({ limite: 500 }); Object.entries(C.filters).forEach(([k, v]) => v && q.set(k, v.replace("T", " ")));
    try { const r = await get("/api/eventos?" + q); C.evList = r.eventos.filter(e => !(C.hideCycle && !C.filters.tipo && isCycle(e))).slice(0, 500); renderEvents(); } catch (e) { toast(e.message, "err"); }
  }
  function renderEvents() {
    const box = $("#evList"); if (!box) return;
    box.innerHTML = C.evList.map(evHTML).join("") || `<div class="empty" style="border:0">Nenhum evento para estes filtros.</div>`;
    $("#evCount").textContent = `${C.evList.length} exibido(s)`;
  }

  OV.init = init; init();
})();
