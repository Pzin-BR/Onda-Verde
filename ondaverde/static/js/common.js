/* Onda Verde — utilidades comuns (API, SSE, mapa, semáforos, modais). */
"use strict";
const OV = (() => {
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const $ = (sel, el = document) => el.querySelector(sel);
  const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];

  async function api(method, url, body) {
    const opt = { method, headers: { "X-Requested-With": "ondaverde" }, credentials: "same-origin" };
    if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
    let r;
    try { r = await fetch(url, opt); } catch (e) { throw Object.assign(new Error("Sem conexão com o servidor."), { status: 0 }); }
    if (r.status === 401 && !url.includes("/auth/login")) { location.href = "/login"; throw new Error("Sessão expirada."); }
    const ct = r.headers.get("content-type") || "";
    const data = ct.includes("json") ? await r.json() : await r.text();
    if (!r.ok) throw Object.assign(new Error((data && data.erro) || "Erro na requisição."), { status: r.status });
    return data;
  }
  const get = u => api("GET", u), post = (u, b) => api("POST", u, b ?? {}), put = (u, b) => api("PUT", u, b), del = u => api("DELETE", u);
  let mapLibraryPromise = null, cartoApiKey = "";
  function mapTileLayer() {
    if (cartoApiKey) {
      return L.tileLayer(`https://basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png?key=${encodeURIComponent(cartoApiKey)}`,
        { maxZoom: 20, attribution: "&copy; OpenStreetMap &copy; CARTO" });
    }
    return L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
      { subdomains: "abc", maxZoom: 19, attribution: "&copy; OpenStreetMap contributors" });
  }
  function loadMapLibrary() {
    if (!window.L) return Promise.reject(new Error("O mapa local não foi carregado."));
    if (!mapLibraryPromise) mapLibraryPromise = get("/api/maps/config").then(({ api_key }) => {
      cartoApiKey = api_key;
      return window.L;
    });
    return mapLibraryPromise;
  }

  // ---------- formatação
  const num = (v, d = 1) => v == null || isNaN(v) ? "—" : Number(v).toLocaleString("pt-BR", { minimumFractionDigits: 0, maximumFractionDigits: d });
  const dist = m => m == null ? "—" : m >= 1000 ? num(m / 1000, 2) + " km" : Math.round(m) + " m";
  const dur = s => { if (s == null || isNaN(s)) return "—"; s = Math.max(0, Math.round(s)); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); };
  const secs = s => s == null ? "—" : num(s, 1) + " s";
  const pct = v => v == null ? "—" : num(v, 1) + "%";
  const atNum = id => "AT-" + String(id).padStart(5, "0");
  const LIGHT_PT = { VERDE: "Verde", AMARELO: "Amarelo", VERMELHO: "Vermelho" };
  const CEN = { COM_ONDA_VERDE: "COM onda verde", SEM_ONDA_VERDE: "SEM onda verde" };
  const STATUS = { EM_ANDAMENTO: "Em andamento", PAUSADO: "Pausado", AGUARDANDO_DESTINO: "Aguardando hospital", CONCLUIDO: "Concluído", INTERROMPIDO: "Interrompido" };
  const FASE = { P_GREEN: "Verde principal", P_YELLOW: "Amarelo principal", CLEAR1: "Todos vermelhos", T_GREEN: "Verde transversal", T_YELLOW: "Amarelo transversal", CLEAR2: "Todos vermelhos" };
  const EVT = {
    SISTEMA_INICIADO: "Sistema iniciado", SISTEMA_EMERGENCIA: "Modo emergência", SISTEMA_NORMAL: "Sistema normal",
    AMBULANCIA_CADASTRADA: "Ambulância cadastrada", AMBULANCIA_EDITADA: "Ambulância editada", AMBULANCIA_EXCLUIDA: "Ambulância excluída",
    ROTA_NAO_CALCULADA: "Rota não calculada",
    CHAMADO_ENVIADO: "Chamado enviado à ambulância", CHAMADO_ACEITO: "Chamado aceito", CHAMADO_RECUSADO: "Chamado recusado",
    ATENDIMENTO_INICIADO: "Atendimento iniciado", DESLOCAMENTO_INICIADO: "Deslocamento iniciado", DESLOCAMENTO_PAUSADO: "Deslocamento pausado",
    DESLOCAMENTO_RETOMADO: "Deslocamento retomado", VELOCIDADE_ALTERADA: "Velocidade alterada", PARADA_SIMULADA: "Parada simulada",
    ETA_RECALCULADO: "ETA recalculado", ROTA_RECALCULADA: "Sugestão de rota atualizada",
    PRIORIDADE_CONCEDIDA: "Prioridade concedida", PRIORIDADE_RECUSADA: "Prioridade recusada",
    SEMAFORO_VERDE: "Semáforo → verde", SEMAFORO_AMARELO: "Semáforo → amarelo", SEMAFORO_VERMELHO: "Semáforo → vermelho",
    PASSAGEM: "Passagem", JANELA_PERDIDA: "Janela perdida", PRIORIDADE_ENCERRADA: "Prioridade encerrada",
    ATENDIMENTO_CONCLUIDO: "Atendimento concluído", ATENDIMENTO_ENCERRADO: "Atendimento encerrado", RETENCAO_MAXIMA: "Retenção máxima",
    CONFIG_ALTERADA: "Configuração", ERRO: "Erro", PRIORIDADE_SOLICITADA: "Prioridade solicitada",
    AMBULANCIA_PAROU: "Ambulância parou no sinal", AMBULANCIA_RETOMOU: "Ambulância retomou", POSICAO_ATUALIZADA: "Posição atualizada",
  };

  // ---------- proveniência da localização
  const georefTag = x => x && x.georef === "REAL" ? '<span class="georef r" title="Posição conferida no mapa">REAL</span>' :
    x && x.georef === "APROXIMADO" ? '<span class="georef a" title="Coordenada aproximada a partir de referências públicas">APROXIMADO</span>' :
    '<span class="georef f" title="Posição fictícia de demonstração">FICTÍCIO</span>';
  function geoNote(rotas) {
    const pts = []; rotas.forEach(r => { pts.push(r.origem, r.destino, ...r.paradas); });
    const uniq = new Map(); pts.forEach(p => uniq.set((p.id || p.semaforo_id) + ":" + p.lat, p)); const all = [...uniq.values()];
    const real = all.filter(p => p.georef === "REAL").length;
    const approx = all.filter(p => p.georef === "APROXIMADO").length;
    const fict = all.length - real - approx;
    if (!all.length) return { txt: "", real: false };
    if (approx) return { txt: `${approx} ponto(s) com coordenadas aproximadas; ${fict} fictício(s)${real ? ` e ${real} conferido(s)` : ""}. O traçado e o movimento são simulados.`, real: false };
    if (!real) return { txt: "Rede de DEMONSTRAÇÃO: posições e rotas SIMULADAS — não representam ruas reais. O movimento é calculado pelo simulador.", real: false };
    if (real === all.length) return { txt: "Posições conferidas no mapa pelo administrador. O movimento e os semáforos continuam SIMULADOS (sem GPS).", real: true };
    return { txt: `${real} de ${all.length} pontos com posição real conferida; os demais são FICTÍCIOS. Movimento simulado (sem GPS).`, real: false };
  }
  // seleção de uma posição clicando no mapa ou digitando coordenadas
  async function pickOnMap(lat, lon) {
    await loadMapLibrary();
    return new Promise(res => {
      const hasInitial = Number.isFinite(+lat) && Number.isFinite(+lon);
      let sel = hasInitial ? { lat: +lat, lon: +lon } : null, done = false, map, marker;
      const start = sel || { lat: -31.3305, lon: -54.1105 };
      const m = modal("Escolher posi\u00e7\u00e3o no mapa", `<p class="muted">Clique no mapa ou informe latitude e longitude. As coordenadas tamb\u00e9m podem ser editadas pelo teclado.</p>
        <div class="form-grid"><div class="field"><label for="pickLat">Latitude</label><input id="pickLat" type="number" step="0.000001" min="-90" max="90" value="${sel ? sel.lat : ""}"></div>
        <div class="field"><label for="pickLon">Longitude</label><input id="pickLon" type="number" step="0.000001" min="-180" max="180" value="${sel ? sel.lon : ""}"></div>
        <div class="field" style="justify-content:flex-end"><span class="field label">&nbsp;</span><button class="btn" type="button" id="pickCoords">Mostrar no mapa</button></div></div>
        <div class="pickmap" id="pickMap" role="region" aria-label="Mapa para selecionar coordenadas"></div>
        <p id="pickTxt" class="muted" style="margin-top:8px" role="status" aria-live="polite">${sel ? `Selecionado: ${sel.lat}, ${sel.lon}` : "Nenhuma posi\u00e7\u00e3o selecionada."}</p>`, { wide: true, actions: [
        { label: "Cancelar", fn: () => { done = true; res(null); } },
        { label: "Usar esta posi\u00e7\u00e3o", cls: "primary", fn: () => { if (!applyCoordinates()) return false; done = true; res(sel); } }] });
      map = L.map(m.body.querySelector("#pickMap")).setView([start.lat, start.lon], 16);
      mapTileLayer().addTo(map);
      if (sel) marker = L.marker([sel.lat, sel.lon], { title: "Ponto do chamado" }).addTo(map);
      const applyCoordinates = () => {
        const latText = m.body.querySelector("#pickLat").value.trim();
        const lonText = m.body.querySelector("#pickLon").value.trim();
        const nextLat = Number(latText), nextLon = Number(lonText);
        if (!latText || !lonText || !Number.isFinite(nextLat) || !Number.isFinite(nextLon) || nextLat < -90 || nextLat > 90 || nextLon < -180 || nextLon > 180) {
          toast("Informe uma latitude entre -90 e 90 e uma longitude entre -180 e 180.", "warn"); return false;
        }
        sel = { lat: +nextLat.toFixed(6), lon: +nextLon.toFixed(6) };
        if (marker) marker.setLatLng([sel.lat, sel.lon]); else marker = L.marker([sel.lat, sel.lon], { title: "Ponto do chamado" }).addTo(map);
        map.setView([sel.lat, sel.lon], Math.max(map.getZoom(), 16));
        m.body.querySelector("#pickTxt").textContent = `Selecionado: ${sel.lat}, ${sel.lon}`;
        return true;
      };
      m.body.querySelector("#pickCoords").onclick = applyCoordinates;
      map.on("click", e => {
        sel = { lat: +e.latlng.lat.toFixed(6), lon: +e.latlng.lng.toFixed(6) };
        m.body.querySelector("#pickLat").value = sel.lat; m.body.querySelector("#pickLon").value = sel.lon;
        if (marker) marker.setLatLng(e.latlng); else marker = L.marker(e.latlng, { title: "Ponto do chamado" }).addTo(map);
        m.body.querySelector("#pickTxt").textContent = `Selecionado: ${sel.lat}, ${sel.lon}`;
      });
      const observer = new MutationObserver(() => { if (!document.body.contains(m.el)) { observer.disconnect(); if (marker) map.removeLayer(marker); map.remove(); if (!done) { done = true; res(null); } } });
      observer.observe(document.body, { childList: true });
    });
  }
  // ---------- evento -> HTML (usado na central, no histórico e no painel da ambulância)
  const evTime = ev => { const [d, t] = (ev.timestamp || "").split(" "); return d === new Date().toLocaleDateString("sv-SE") ? t : (d || "").slice(5).split("-").reverse().join("/") + " " + t; };
  function evHTML(ev) {
    return `<div class="ev ${esc(ev.severidade)}" data-id="${ev.id || ""}"><span class="t">${esc(evTime(ev))}</span><span class="visually-hidden">Severidade: ${esc(ev.severidade)}.</span><i class="sev" aria-hidden="true"></i><div><b>${esc(EVT[ev.tipo] || ev.tipo)}</b> — ${esc(ev.descricao)}
      <div class="meta">${ev.semaforo_id ? `<span class="chip gray">${esc(ev.semaforo_id)}</span>` : ""}${ev.ambulancia ? `<span class="chip blue">${esc(ev.ambulancia)}</span>` : ""}${ev.atendimento_id ? `<span class="chip gray">${atNum(ev.atendimento_id)}</span>` : ""}</div></div></div>`;
  }

  // ---------- ícones (conjunto único, traço 1.8)
  const P = {
    map: '<path d="M9 3 3 5v16l6-2 6 2 6-2V3l-6 2-6-2zM9 3v16M15 5v16"/>',
    amb: '<path d="M3 16V7h11v9M14 10h4l3 3v3h-7"/><circle cx="7" cy="17" r="2"/><circle cx="17" cy="17" r="2"/><path d="M8.5 9v3M7 10.5h3"/>',
    users: '<circle cx="9" cy="8" r="3.2"/><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6M17 11a3 3 0 1 0 0-6M21 20c0-2.6-1.7-4.8-4-5.6"/>',
    route: '<circle cx="6" cy="18" r="2.5"/><circle cx="18" cy="6" r="2.5"/><path d="M8.5 18H15a3 3 0 0 0 0-6H9a3 3 0 0 1 0-6h6.5"/>',
    list: '<path d="M8 6h13M8 12h13M8 18h13M3.5 6h.01M3.5 12h.01M3.5 18h.01"/>',
    chart: '<path d="M4 20V4M4 20h16M8 16v-5M13 16V8M18 16v-9"/>',
    light: '<rect x="8" y="2.5" width="8" height="19" rx="3"/><circle cx="12" cy="7" r="1.4"/><circle cx="12" cy="12" r="1.4"/><circle cx="12" cy="17" r="1.4"/>',
    play: '<path d="M7 4.5v15l12-7.5z"/>', pause: '<path d="M8 5v14M16 5v14"/>', stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    logout: '<path d="M15 4h4a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1h-4M10 8l-4 4 4 4M6 12h10"/>',
    plus: '<path d="M12 5v14M5 12h14"/>', edit: '<path d="M4 20h4L19 9l-4-4L4 16v4zM13 7l4 4"/>', trash: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
    down: '<path d="M12 4v11M7 11l5 5 5-5M5 20h14"/>', menu: '<path d="M4 6h16M4 12h16M4 18h16"/>', eye: '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>', bolt: '<path d="M13 3 5 14h6l-1 7 8-11h-6z"/>', flag: '<path d="M5 21V4M5 4h11l-2 4 2 4H5"/>',
    up: '<path d="M12 20V9M7 13l5-5 5 5"/>', check: '<path d="m5 12 5 5 9-10"/>', alert: '<path d="M12 4 2.5 20h19zM12 10v4M12 17h.01"/>',
  };
  const icon = (n, s = 18) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${P[n] || ""}</svg>`;
  const ambSVG = (c = "#dc2626") => `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="${c}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 16V7h11v9M14 10h4l3 3v3h-7"/><circle cx="7" cy="17" r="2"/><circle cx="17" cy="17" r="2"/><path d="M8.5 9v3M7 10.5h3"/></svg>`;

  // ---------- semáforo visual
  function tl(luz, label, big) {
    const description = `${label || "Semáforo"}: ${LIGHT_PT[luz] || luz}`;
    return `<div class="tl ${big ? "big" : ""}" role="img" aria-label="${esc(description)}" title="${esc(description)}"><div class="box" aria-hidden="true">
      <i class="lamp r ${luz === "VERMELHO" ? "on" : ""}"></i><i class="lamp y ${luz === "AMARELO" ? "on" : ""}"></i><i class="lamp g ${luz === "VERDE" ? "on" : ""}"></i></div>${label ? `<small>${esc(label)}</small>` : ""}</div>`;
  }
  const LC = { VERDE: "#22c55e", AMARELO: "#fbbf24", VERMELHO: "#ef4444" };
  function semIconHTML(s, axisLuz) {
    const p = LC[s.luz_principal], t = LC[s.luz_transversal];
    const ring = s.situacao === "PRIORIDADE" ? '<span class="ring"></span>' : s.situacao === "PREPARANDO" ? '<span class="ring prep"></span>' : "";
    const geo = s.georef === "REAL" ? '<span class="geo-mark real" title="Localização real conferida">R</span>' :
      s.georef === "APROXIMADO" ? '<span class="geo-mark approx" title="Localização aproximada">~</span>' :
      '<span class="geo-mark demo" title="Localização fictícia de demonstração">D</span>';
    return `<div class="sem-pin">${ring}<svg width="30" height="30" viewBox="0 0 30 30"><circle cx="15" cy="15" r="14" fill="#0b1d15" stroke="#fff" stroke-width="2"/>
      <rect x="5" y="12.5" width="20" height="5" rx="2.5" fill="${p}"/><rect x="12.5" y="5" width="5" height="20" rx="2.5" fill="${t}"/></svg>${geo}<span class="id">${esc(s.id)}</span></div>`;
  }
  function placeInfo(place) {
    const name = String(place.nome || "").toLocaleLowerCase("pt-BR");
    if (place.tipo === "BASE") return { kind: "base", label: "Base SAMU", tag: "BASE SAMU" };
    if (place.id === "HOSP1" || name.includes("upa")) return { kind: "upa", label: "Unidade de Pronto Atendimento", tag: "UPA" };
    if (place.id === "HOSP2" || name.includes("santa casa")) return { kind: "santa-casa", label: "Hospital Santa Casa de Caridade", tag: "SANTA CASA" };
    return { kind: "hospital", label: "Hospital", tag: "HOSPITAL" };
  }
  function placeIconHTML(kind, tag) {
    const glyphs = {
      base: ambSVG("#fff"),
      upa: '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="3.2" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg>',
      "santa-casa": '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 21h18M5 21V6l7-3 7 3v15M9 21v-5h6v5"/><path d="M12 7v5M9.5 9.5h5"/></svg>',
      hospital: '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 21h18M5 21V6l7-3 7 3v15M9 21v-5h6v5"/><path d="M12 7v5M9.5 9.5h5"/></svg>',
    };
    return `<span class="place-marker-wrap"><span class="place-pin ${kind}">${glyphs[kind]}</span><span class="place-tag">${tag}</span></span>`;
  }

  // ---------- toasts / modais
  function toast(msg, kind) {
    let w = $(".toast-wrap"); if (!w) { w = document.createElement("div"); w.className = "toast-wrap"; w.setAttribute("aria-live", "polite"); w.setAttribute("aria-atomic", "false"); document.body.appendChild(w); }
    const t = document.createElement("div"); t.className = "toast " + (kind || ""); t.setAttribute("role", kind === "err" ? "alert" : "status"); t.textContent = msg; w.appendChild(t);
    setTimeout(() => t.remove(), kind === "err" ? 6000 : 3500);
  }
  let modalSeq = 0;
  function modal(title, html, { wide, actions } = {}) {
    const opener = document.activeElement;
    const titleId = `ov-dialog-title-${++modalSeq}`;
    const bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal ${wide ? "wide" : ""}" role="dialog" aria-modal="true" aria-labelledby="${titleId}" tabindex="-1"><h2 id="${titleId}">${esc(title)}</h2><div class="mbody">${html}</div><div class="actions"></div></div>`;
    document.body.appendChild(bg);
    const dialog = $(".modal", bg);
    const focusables = () => $$('a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])', dialog).filter(el => el.getClientRects().length);
    const close = () => {
      bg.remove(); document.removeEventListener("keydown", onKey);
      if (opener && opener.isConnected && opener.focus) opener.focus();
    };
    const onKey = e => {
      if (e.key === "Escape") { e.preventDefault(); close(); return; }
      if (e.key !== "Tab") return;
      const items = focusables();
      if (!items.length) { e.preventDefault(); dialog.focus(); return; }
      const first = items[0], last = items[items.length - 1];
      if (e.shiftKey && (document.activeElement === first || !dialog.contains(document.activeElement))) {
        e.preventDefault(); last.focus();
      } else if (!e.shiftKey && (document.activeElement === last || !dialog.contains(document.activeElement))) {
        e.preventDefault(); first.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    bg.addEventListener("mousedown", e => { if (e.target === bg) close(); });
    const act = $(".actions", bg);
    (actions || [{ label: "Fechar" }]).forEach(a => {
      const b = document.createElement("button"); b.className = "btn " + (a.cls || ""); b.textContent = a.label;
      b.onclick = async () => { if (!a.fn) return close(); b.disabled = true; try { const r = await a.fn(bg); if (r !== false) close(); } catch (e) { toast(e.message, "err"); } finally { b.disabled = false; } };
      act.appendChild(b);
    });
    const initial = focusables()[0] || dialog;
    requestAnimationFrame(() => initial.focus());
    return { el: bg, close, body: $(".mbody", bg) };
  }
  const confirmBox = (msg, label = "Confirmar") => new Promise(res => {
    let done = false; const m = modal("Confirmação", `<p>${esc(msg)}</p>`, { actions: [
      { label: "Cancelar", fn: () => { done = true; res(false); } }, { label, cls: "danger", fn: () => { done = true; res(true); } }] });
    new MutationObserver(() => { if (!document.body.contains(m.el) && !done) { done = true; res(false); } }).observe(document.body, { childList: true });
  });

  // ---------- stream em tempo real (SSE + reserva por polling)
  function connect({ onState, onEvent, onStatus }) {
    let es, poll, alive = true;
    const status = (ok, txt) => onStatus && onStatus(ok, txt);
    const startPoll = () => { if (poll) return; poll = setInterval(async () => { try { onState(await get("/api/estado")); status(false, "Atualizando (modo reserva)"); } catch (e) { status(false, "Sem conexão"); } }, 1000); };
    const open = () => {
      es = new EventSource("/api/stream");
      es.addEventListener("estado", e => { if (poll) { clearInterval(poll); poll = null; } status(true, "Ao vivo"); onState(JSON.parse(e.data)); });
      es.addEventListener("evento", e => onEvent && onEvent(JSON.parse(e.data)));
      es.onerror = async () => {
        status(false, "Reconectando…");
        try { await get("/api/auth/me"); } catch (x) { if (x.status === 0) startPoll(); return; }
        if (es.readyState === 2 && alive) { startPoll(); setTimeout(() => { if (alive && es.readyState === 2) open(); }, 3000); }
      };
    };
    open();
    return { close() { alive = false; es && es.close(); poll && clearInterval(poll); } };
  }

  // ---------- mapa Leaflet com tiles CARTO
  class OVMap {
    constructor(el, { center = [-31.3305, -54.1105], zoom = 15 } = {}) {
      if (!window.L) throw new Error("Leaflet nao foi carregado.");
      el.setAttribute("role", "region"); el.setAttribute("aria-label", "Mapa interativo de ambulancias, semaforos e rotas");
      this.box = el.parentElement; this.note = document.createElement("div"); this.note.className = "map-note"; this.box.appendChild(this.note);
      this.sem = {}; this.amb = {}; this.places = {}; this.net = {}; this.layers = { roads: [], routes: [], preview: [], focus: [] }; this._fit = false;
      this.map = L.map(el).setView(center, zoom);
      mapTileLayer().addTo(this.map);
    }
    poly(r) { return r.trajeto ? r.trajeto.map(p => [+p.lat, +p.lon]) :
      [[+r.origem.lat, +r.origem.lon], ...r.paradas.map(p => [+p.lat, +p.lon]), [+r.destino.lat, +r.destino.lon]]; }
    clear(name) { this.layers[name].forEach(x => this.map.removeLayer(x)); this.layers[name] = []; }
    line(name, points, options = {}) {
      if (!points || points.length < 2) return null;
      const path = points.map(x => Array.isArray(x) ? [+x[0], +x[1]] : [+x.lat, +(x.lng ?? x.lon)]);
      const p = L.polyline(path, { color: options.strokeColor, weight: options.strokeWeight, opacity: options.strokeOpacity }).addTo(this.map);
      this.layers[name].push(p); return p;
    }
    fitPoints(points, padding = 48) {
      if (!points || !points.length) return;
      const coords = points.map(p => Array.isArray(p) ? p : [+p.lat, +(p.lng ?? p.lon)]);
      if (coords.length === 1) this.map.setView(coords[0], Math.max(this.map.getZoom(), 15));
      else this.map.fitBounds(L.latLngBounds(coords), { padding: [padding, padding] });
    }
    setNetwork(rotas) {
      this.net = {}; this.clear("roads"); this.clear("routes"); rotas.forEach(r => this.net[r.id] = r);
      const gn = geoNote(rotas); this.note.textContent = gn.txt ? gn.txt + " Rotas automáticas: caminho calculado nas ruas do OpenStreetMap; semáforos só entram se estiverem no caminho." : ""; this.note.classList.toggle("real", gn.real); this.note.style.display = gn.txt ? "" : "none";
      const all = [];
      rotas.forEach(r => {
        const path = this.poly(r); all.push(...path);
        const pl = this.line("routes", path, { strokeColor: "#6b7a72", strokeWeight: 4, strokeOpacity: .75 });
        if (pl) pl.on("click", e => L.popup().setLatLng(e.latlng).setContent(esc(r.nome) + " · " + dist(r.distancia_total_m)).openOn(this.map));
        [[r.origem, "#2563eb"], [r.destino, "#7c3aed"]].forEach(([point, color]) => {
          this.layers.routes.push(L.circleMarker([+point.lat, +point.lon], { radius: 7, color: "#fff", weight: 2, fillColor: color, fillOpacity: 1 }).bindTooltip(esc(point.nome)).addTo(this.map));
        });
      });
      if (all.length && !this._fit) { this.fitPoints(all); this._fit = true; }
    }
    setLocations(locais, mapPoints = []) {
      const points = locais.filter(place => place.tipo === "BASE" || place.tipo === "HOSPITAL");
      const ids = new Set(points.map(place => place.id));
      points.forEach(place => {
        const info = placeInfo(place), label = `${place.nome} · ${info.label}`;
        const icon = L.divIcon({ className: "place-marker", html: placeIconHTML(info.kind, esc(info.tag)),
          iconSize: [112, 54], iconAnchor: [56, 18] });
        let marker = this.places[place.id];
        if (!marker) {
          marker = this.places[place.id] = L.marker([+place.lat, +place.lon], { title: label, zIndexOffset: 300, icon }).addTo(this.map);
          marker.bindTooltip(esc(place.nome)).bindPopup(`<b>${esc(place.nome)}</b><br>${esc(info.label)}`);
        } else {
          marker.setLatLng([+place.lat, +place.lon]).setTooltipContent(esc(place.nome))
            .setPopupContent(`<b>${esc(place.nome)}</b><br>${esc(info.label)}`).setIcon(icon);
        }
      });
      Object.keys(this.places).forEach(id => {
        if (!ids.has(id)) { this.map.removeLayer(this.places[id]); delete this.places[id]; }
      });
      if (!this._fit && (points.length || mapPoints.length)) {
        this.fitPoints([...mapPoints, ...points]);
        this._fit = true;
      }
    }
    updateSemaforos(list) {
      if (list.length && !this._fit) { this.fitPoints(list.map(s => [s.lat, s.lon])); this._fit = true; }
      list.forEach(s => {
        const label = "Semaforo " + s.id + ", " + (s.nome || "cruzamento") + ". " + s.via_principal + ": " + (LIGHT_PT[s.luz_principal] || s.luz_principal) +
          "; " + s.via_transversal + ": " + (LIGHT_PT[s.luz_transversal] || s.luz_transversal) + ". Estado: " +
          (s.situacao === "PRIORIDADE" ? "prioridade" : s.situacao === "PREPARANDO" ? "preparando" : "normal") + ".";
        let marker = this.sem[s.id];
        if (!marker) {
          marker = this.sem[s.id] = L.marker([+s.lat, +s.lon], { zIndexOffset: 100, icon: L.divIcon({ className: "", html: semIconHTML(s), iconSize: [40, 42], iconAnchor: [20, 20] }) }).addTo(this.map);
          marker.bindTooltip(esc(label)).bindPopup("<b>" + esc(s.nome || s.id) + "</b><br>" + esc(label)); marker.on("click", () => marker.openPopup());
        }
        marker.setLatLng([+s.lat, +s.lon]).setTooltipContent(esc(label)).bindPopup("<b>" + esc(s.nome || s.id) + "</b><br>" + esc(label));
        marker.setIcon(L.divIcon({ className: "", html: semIconHTML(s), iconSize: [40, 42], iconAnchor: [20, 20] }));
      });
      Object.keys(this.sem).forEach(id => { if (!list.find(s => s.id === id)) { this.map.removeLayer(this.sem[id]); delete this.sem[id]; } });
    }
    updateAmbulancias(list, selected) {
      this.clear("focus"); const seen = new Set();
      list.forEach(a => {
        seen.add(a.codigo); const sel = selected == null || selected === a.codigo;
        if (!a.finalizado || a.finalizado_ha_s < 15) {
          this.line("focus", a.trecho_percorrido, { strokeColor: "#4b5a52", strokeWeight: 6, strokeOpacity: .85 });
          this.line("focus", a.trecho_restante, { strokeColor: sel ? "#16a34a" : "#6b7a72", strokeWeight: 6, strokeOpacity: .95 });
        }
        let marker = this.amb[a.codigo];
        const label = "Ambulancia " + a.codigo + ", " + STATUS[a.status] + ", " + num(a.v_kmh, 0) + " km por hora" + (a.pausado ? ", pausada" : "") + ".";
        const markerColor = a.finalizado ? "#6b7280" : a.pausado ? "#d97706" : "#dc2626";
        const pinState = a.finalizado ? " done" : a.pausado ? " paused" : "";
        const icon = L.divIcon({ className: "amb-marker", html: `<span class="amb-marker-wrap"><span class="amb-pin${pinState}">${ambSVG(markerColor)}</span><span class="amb-tag">${esc(a.codigo)}</span></span>`, iconSize: [44, 54], iconAnchor: [22, 17] });
        if (!marker) {
          marker = this.amb[a.codigo] = L.marker([+a.lat, +a.lon], { title: label, zIndexOffset: 1000, icon }).addTo(this.map);
          marker.bindTooltip(esc(label)).bindPopup("<b>" + esc(a.codigo) + "</b>"); marker.on("click", () => marker.openPopup());
        }
        marker.setLatLng([+a.lat, +a.lon]).setTooltipContent(esc(label)).setPopupContent("<b>" + esc(a.codigo) + "</b> · " + num(a.v_kmh, 0) + " km/h (sensor simulado) · " + esc(STATUS[a.status])).setIcon(icon);
      });
      Object.keys(this.amb).forEach(code => { if (!seen.has(code)) { this.map.removeLayer(this.amb[code]); delete this.amb[code]; } });
    }
    fitRoute(r) {
      if (!r) return;
      const points = this.poly(r);
      if (r.trajeto) {
        this.clear("preview");
        const line = this.line("preview", points, { strokeColor: "#f59e0b", strokeWeight: 7, strokeOpacity: .95 });
        if (line) line.on("click", e => L.popup().setLatLng(e.latlng).setContent(esc(r.nome)).openOn(this.map));
      }
      this.fitPoints(points);
    }
    containsPoint(lat, lon, margin = .35) {
      const bounds = this.map.getBounds(), p = L.latLng(+lat, +lon);
      const latPad = (bounds.getNorth() - bounds.getSouth()) * margin, lonPad = (bounds.getEast() - bounds.getWest()) * margin;
      return p.lat < bounds.getNorth() - latPad && p.lat > bounds.getSouth() + latPad && p.lng < bounds.getEast() - lonPad && p.lng > bounds.getWest() + lonPad;
    }
    panTo(lat, lon) { this.map.panTo([+lat, +lon]); }
    destroy() {
      Object.keys(this.layers).forEach(k => this.clear(k)); this.note.remove(); this.map.remove(); this.map = null;
    }
  }
  return { views: {}, evHTML, georefTag, geoNote, pickOnMap, loadMapLibrary, esc, $, $$, api, get, post, put, del, num, dist, dur, secs, pct, atNum, LIGHT_PT, CEN, STATUS, FASE, EVT, icon, ambSVG, tl, toast, modal, confirmBox, connect, OVMap, LC };
})();
