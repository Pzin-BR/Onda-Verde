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
  const tileLayer = () => L.tileLayer("https://basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png?key=cb1_5ihy_1_782b7536e4f72f98ab4a61da", {
    maxZoom: 19, attribution: "&copy; OpenStreetMap contributors &copy; CARTO",
  });
  // seleção de uma posição clicando no mapa (referência visual: OpenStreetMap; sem internet, mostra só a grade)
  function pickOnMap(lat, lon) {
    return new Promise(res => {
      let sel = null, done = false;
      const m = modal("Escolher posição no mapa", `<p class="muted" style="margin-top:-6px">Clique no ponto desejado (use o zoom para acompanhar a rua real). Sem internet o mapa de fundo não carrega, mas as coordenadas continuam funcionando.</p><div class="pickmap" id="pickMap"></div><p id="pickTxt" class="muted" style="margin-top:8px">Nenhuma posição escolhida.</p>`, { wide: true, actions: [
        { label: "Cancelar", fn: () => { done = true; res(null); } },
        { label: "Usar esta posição", cls: "primary", fn: () => { if (!sel) { toast("Clique no mapa para escolher.", "warn"); return false; } done = true; res(sel); } }] });
      const map = L.map(m.body.querySelector("#pickMap")).setView([lat || -31.3305, lon || -54.1105], 16);
      tileLayer().addTo(map);
      let mk = null; if (lat && lon) { mk = L.marker([lat, lon]).addTo(map); }
      map.on("click", e => { sel = { lat: +e.latlng.lat.toFixed(6), lon: +e.latlng.lng.toFixed(6) }; if (mk) mk.setLatLng(e.latlng); else mk = L.marker(e.latlng).addTo(map); m.body.querySelector("#pickTxt").textContent = `Escolhido: ${sel.lat}, ${sel.lon}`; });
      setTimeout(() => map.invalidateSize(), 150);
      new MutationObserver(() => { if (!document.body.contains(m.el)) { map.remove(); if (!done) { done = true; res(null); } } }).observe(document.body, { childList: true });
    });
  }

  // ---------- evento -> HTML (usado na central, no histórico e no painel da ambulância)
  const evTime = ev => { const [d, t] = (ev.timestamp || "").split(" "); return d === new Date().toLocaleDateString("sv-SE") ? t : (d || "").slice(5).split("-").reverse().join("/") + " " + t; };
  function evHTML(ev) {
    return `<div class="ev ${esc(ev.severidade)}" data-id="${ev.id || ""}"><span class="t">${esc(evTime(ev))}</span><i class="sev"></i><div><b>${esc(EVT[ev.tipo] || ev.tipo)}</b> — ${esc(ev.descricao)}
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
    return `<div class="tl ${big ? "big" : ""}" title="${esc(label || "")}: ${LIGHT_PT[luz] || luz}"><div class="box">
      <i class="lamp r ${luz === "VERMELHO" ? "on" : ""}"></i><i class="lamp y ${luz === "AMARELO" ? "on" : ""}"></i><i class="lamp g ${luz === "VERDE" ? "on" : ""}"></i></div>${label ? `<small>${esc(label)}</small>` : ""}</div>`;
  }
  const LC = { VERDE: "#22c55e", AMARELO: "#fbbf24", VERMELHO: "#ef4444" };
  function semIconHTML(s, axisLuz) {
    const p = LC[s.luz_principal], t = LC[s.luz_transversal];
    const ring = s.situacao === "PRIORIDADE" ? '<span class="ring"></span>' : s.situacao === "PREPARANDO" ? '<span class="ring prep"></span>' : "";
    return `<div class="sem-pin">${ring}<svg width="30" height="30" viewBox="0 0 30 30"><circle cx="15" cy="15" r="14" fill="#0b1d15" stroke="#fff" stroke-width="2"/>
      <rect x="5" y="12.5" width="20" height="5" rx="2.5" fill="${p}"/><rect x="12.5" y="5" width="5" height="20" rx="2.5" fill="${t}"/></svg><span class="id">${esc(s.id)}</span></div>`;
  }

  // ---------- toasts / modais
  function toast(msg, kind) {
    let w = $(".toast-wrap"); if (!w) { w = document.createElement("div"); w.className = "toast-wrap"; document.body.appendChild(w); }
    const t = document.createElement("div"); t.className = "toast " + (kind || ""); t.textContent = msg; w.appendChild(t);
    setTimeout(() => t.remove(), kind === "err" ? 6000 : 3500);
  }
  function modal(title, html, { wide, actions } = {}) {
    const bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal ${wide ? "wide" : ""}" role="dialog" aria-modal="true"><h2>${esc(title)}</h2><div class="mbody">${html}</div><div class="actions"></div></div>`;
    document.body.appendChild(bg);
    const close = () => { bg.remove(); document.removeEventListener("keydown", onKey); };
    const onKey = e => { if (e.key === "Escape") close(); };
    document.addEventListener("keydown", onKey);
    bg.addEventListener("mousedown", e => { if (e.target === bg) close(); });
    const act = $(".actions", bg);
    (actions || [{ label: "Fechar" }]).forEach(a => {
      const b = document.createElement("button"); b.className = "btn " + (a.cls || ""); b.textContent = a.label;
      b.onclick = async () => { if (!a.fn) return close(); b.disabled = true; try { const r = await a.fn(bg); if (r !== false) close(); } catch (e) { toast(e.message, "err"); } finally { b.disabled = false; } };
      act.appendChild(b);
    });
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

  // ---------- mapa (Leaflet + OpenStreetMap; esquema offline automático)
  class OVMap {
    constructor(el, { center = [-31.3305, -54.1105], zoom = 15, followLayer = true } = {}) {
      this.box = el.parentElement; this.note = document.createElement("div"); this.note.className = "map-note"; this.box.appendChild(this.note); this.sem = {}; this.amb = {}; this.routeLayers = {}; this.net = {};
      this.map = L.map(el, { zoomControl: true, attributionControl: true }).setView(center, zoom);
      this.tiles = tileLayer();
      this.ok = 0; this.bad = 0; this.offline = false;
      this.tiles.on("tileload", () => { this.ok++; });
      this.tiles.on("tileerror", () => { this.bad++; if (!this.ok && this.bad >= 3) this.goOffline(); });
      this.tiles.addTo(this.map);
      setTimeout(() => { if (!this.ok) this.goOffline(); }, 6000);
      this.roads = L.layerGroup().addTo(this.map);
      this.routes = L.layerGroup().addTo(this.map); this.preview = L.layerGroup().addTo(this.map); this.focus = L.layerGroup().addTo(this.map);
      this.semLayer = L.layerGroup().addTo(this.map); this.ambLayer = L.layerGroup().addTo(this.map);
      setTimeout(() => this.map.invalidateSize(), 200);
    }
    goOffline() { if (this.offline) return; this.offline = true; this.map.removeLayer(this.tiles); this.box.classList.add("map-offline"); this.drawRoads(); }
    drawRoads() {
      this.roads.clearLayers(); if (!this.offline) return;
      Object.values(this.net).forEach(r => L.polyline(this.poly(r), { color: "#c4d2c9", weight: 12, lineCap: "round", opacity: .9 }).addTo(this.roads));
    }
    poly(r) { return r.trajeto ? r.trajeto.map(p => [p.lat, p.lon]) : [[r.origem.lat, r.origem.lon], ...r.paradas.map(p => [p.lat, p.lon]), [r.destino.lat, r.destino.lon]]; }
    setNetwork(rotas) {
      this.net = {}; rotas.forEach(r => this.net[r.id] = r); this.routes.clearLayers(); this.drawRoads();
      const gn = geoNote(rotas); this.note.textContent = gn.txt; this.note.classList.toggle("real", gn.real); this.note.style.display = gn.txt ? "" : "none";
      const all = [];
      rotas.forEach(r => {
        const pl = this.poly(r); all.push(...pl);
        const refLabel = r.georef === "REAL" ? "pontos reais" : r.georef === "APROXIMADO" ? "pontos aproximados" : "pontos fictícios";
        L.polyline(pl, { color: "#6b7a72", weight: 3, dashArray: "6 7", opacity: .8 }).bindTooltip(`${esc(r.nome)} · ${dist(r.distancia_total_m)} · rota SIMULADA (${refLabel})`, { sticky: true }).addTo(this.routes);
        [[r.origem, "#2563eb"], [r.destino, "#7c3aed"]].forEach(([l, c]) => L.circleMarker([l.lat, l.lon], { radius: 7, color: "#fff", weight: 2, fillColor: c, fillOpacity: 1 }).bindTooltip(l.nome).addTo(this.routes));
        (r.trajeto || []).filter(p => p.kind === "chamado").forEach(p => L.circleMarker([p.lat, p.lon], { radius: 8, color: "#fff", weight: 2, fillColor: "#f97316", fillOpacity: 1 }).bindTooltip(`Chamado: ${esc(p.nome)}`).addTo(this.routes));
      });
      if (all.length && !this._fit) { this._fit = true; this.map.fitBounds(L.latLngBounds(all).pad(.15)); }
    }
    updateSemaforos(list) {
      list.forEach(s => {
        const html = semIconHTML(s);
        let m = this.sem[s.id];
        if (!m) {
          m = this.sem[s.id] = L.marker([s.lat, s.lon], { icon: L.divIcon({ html, className: "", iconSize: [30, 30], iconAnchor: [15, 15] }), zIndexOffset: 100 }).addTo(this.semLayer);
          m.bindTooltip("", { direction: "top", offset: [0, -14] });
        }
        if (m._html !== html) { m._html = html; m.setIcon(L.divIcon({ html, className: "", iconSize: [30, 30], iconAnchor: [15, 15] })); }
        const posLabel = s.georef === "REAL" ? "real (conferida)" : s.georef === "APROXIMADO" ? "aproximada" : "fictícia (demonstração)";
        m.setTooltipContent(`<b>${esc(s.nome || s.id)}</b> · ${esc(FASE[s.fase])}<br>Principal (${esc(s.via_principal)}): ${LIGHT_PT[s.luz_principal]}<br>Transversal (${esc(s.via_transversal)}): ${LIGHT_PT[s.luz_transversal]}<br>Próx. mudança: ${num(s.proxima_mudanca_s, 0)} s<br>Posição: ${posLabel}${s.ambulancia_prioridade ? "<br>Prioridade: " + esc(s.ambulancia_prioridade) : ""}`);
      });
      Object.keys(this.sem).forEach(id => { if (!list.find(s => s.id === id)) { this.semLayer.removeLayer(this.sem[id]); delete this.sem[id]; } });
    }
    updateAmbulancias(list, selected) {
      this.focus.clearLayers(); const seen = new Set();
      list.forEach(a => {
        seen.add(a.codigo); const sel = selected == null || selected === a.codigo;
        if (!a.finalizado || a.finalizado_ha_s < 15) {
          L.polyline(a.trecho_percorrido, { color: "#4b5a52", weight: 6, opacity: .85 }).addTo(this.focus);
          L.polyline(a.trecho_restante, { color: sel ? "#16a34a" : "#6b7a72", weight: 6, opacity: .95 }).addTo(this.focus);
        }
        const cls = a.finalizado ? "done" : a.pausado ? "paused" : "";
        const html = `<div class="amb-pin ${cls}">${ambSVG(a.finalizado ? "#6b7280" : "#dc2626")}</div><div class="amb-tag">${esc(a.codigo)}</div>`;
        let m = this.amb[a.codigo];
        if (!m) m = this.amb[a.codigo] = L.marker([a.lat, a.lon], { icon: L.divIcon({ html, className: "amb-marker", iconSize: [34, 34], iconAnchor: [17, 17] }), zIndexOffset: 1000 }).addTo(this.ambLayer);
        if (m._cls !== cls) { m._cls = cls; m.setIcon(L.divIcon({ html, className: "amb-marker", iconSize: [34, 34], iconAnchor: [17, 17] })); }
        m.setLatLng([a.lat, a.lon]);
        m.bindTooltip(`${esc(a.codigo)} · ${num(a.v_kmh, 0)} km/h (sensor simulado) · ${esc(STATUS[a.status])}`);
      });
      Object.keys(this.amb).forEach(c => { if (!seen.has(c)) { this.ambLayer.removeLayer(this.amb[c]); delete this.amb[c]; } });
    }
    fitRoute(r) {
      if (!r) return;
      const pts = this.poly(r);
      if (r.trajeto) {
        this.preview.clearLayers();
        L.polyline(pts, { color: "#f59e0b", weight: 6, opacity: .95 }).addTo(this.preview);
        r.trajeto.filter(p => p.kind === "chamado").forEach(p => L.circleMarker([p.lat, p.lon], { radius: 9, color: "#fff", weight: 2, fillColor: "#f97316", fillOpacity: 1 }).bindTooltip(`Chamado: ${esc(p.nome)}`).addTo(this.preview));
      }
      this.map.fitBounds(L.latLngBounds(pts).pad(.2));
    }
  }
  return { views: {}, evHTML, georefTag, geoNote, pickOnMap, esc, $, $$, api, get, post, put, del, num, dist, dur, secs, pct, atNum, LIGHT_PT, CEN, STATUS, FASE, EVT, icon, ambSVG, tl, toast, modal, confirmBox, connect, OVMap, LC };
})();
