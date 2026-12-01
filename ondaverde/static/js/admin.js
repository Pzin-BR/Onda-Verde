/* Telas administrativas: ambulâncias, rotas e semáforos, histórico, resultados. */
"use strict";
(() => {
  const { $, $$, esc, num, dist, dur, secs, pct, icon, toast, modal, confirmBox, get, post, put, del } = OV;
  const A = () => OV.APP;
  const head = (t, p, extra = "") => `<div class="page-head"><div><h1>${t}</h1><p>${p}</p></div><div class="row">${extra}</div></div>`;
  const demoTag = r => (r.demo ? ' <span class="demo" title="Cadastro de demonstração">DEMO</span>' : "") + (r.georef ? " " + OV.georefTag(r) : "");
  const field = (id, label, val = "", attrs = "") => `<div class="field"><label for="${id}">${label}</label><input id="${id}" value="${esc(val)}" ${attrs}></div>`;
  const V = id => $("#" + id).value;
  const charts = [];
  const killCharts = () => { while (charts.length) charts.pop().destroy(); };
  const mkChart = (el, cfg) => {
    const title = cfg.options?.plugins?.title?.text;
    const titleText = Array.isArray(title) ? title.join(". ") : title || "Gráfico";
    const summaries = (cfg.data.datasets || []).map(ds => {
      const values = (ds.data || []).map(point => Number(typeof point === "object" ? point?.y : point)).filter(Number.isFinite);
      if (!values.length) return `${ds.label || "Série"}: sem valores numéricos.`;
      const bounds = values.reduce((out, value) => [Math.min(out[0], value), Math.max(out[1], value)], [Infinity, -Infinity]);
      return `${ds.label || "Série"}: ${values.length} pontos, de ${num(bounds[0], 1)} a ${num(bounds[1], 1)}.`;
    });
    el.setAttribute("role", "img"); el.setAttribute("aria-label", `${titleText}. ${summaries.join(" ")}`);
    const c = new Chart(el, cfg); charts.push(c); return c;
  };
  const GREEN = "#16a34a", GRAY = "#9aa5a0", AMBER = "#f59e0b";
  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily; Chart.defaults.color = "#5f6d66";

  // ============================================================ AMBULÂNCIAS
  OV.views.ambulancias = {
    async mount(root) {
      root.innerHTML = head("Ambulâncias", "Cadastro com identificador digital e PIN da equipe (substitui a identificação por RFID).", `<button class="btn primary" id="nova">${icon("plus", 16)} Nova ambulância</button>`) + `<section class="card"><div class="table-wrap" id="tbl"></div></section>`;
      $("#nova").onclick = () => form();
      await this.refresh();
    },
    async refresh() {
      await OV.reloadRefs(); const rows = A().ambs;
      $("#tbl").innerHTML = rows.length ? `<table><thead><tr><th>Identificador</th><th>Nome</th><th>Placa</th><th>Tipo</th><th>Situação</th><th></th></tr></thead><tbody>${rows.map(a => `<tr>
        <td><b class="mono">${esc(a.codigo)}</b>${demoTag(a)}</td><td>${esc(a.nome || "—")}</td><td class="mono">${esc(a.placa || "—")}</td><td>${esc(a.tipo)}</td>
        <td>${a.em_atendimento ? '<span class="chip red">Em atendimento</span>' : '<span class="chip green">Disponível</span>'}</td>
        <td class="nowrap" style="text-align:right"><a class="btn sm" href="/ambulancia?amb=${encodeURIComponent(a.codigo)}" target="_blank" rel="noopener">${icon("eye", 14)} Painel</a>
        <button class="btn sm" data-e="${esc(a.codigo)}">${icon("edit", 14)} Editar</button> <button class="btn sm danger" data-d="${esc(a.codigo)}">${icon("trash", 14)} Excluir</button></td></tr>`).join("")}</tbody></table>`
        : `<div class="empty">Nenhuma ambulância cadastrada.</div>`;
      $$("[data-e]").forEach(b => b.onclick = () => form(rows.find(r => r.codigo === b.dataset.e)));
      $$("[data-d]").forEach(b => b.onclick = async () => { if (await confirmBox(`Excluir a ambulância ${b.dataset.d}? Se houver histórico, ela será apenas inativada.`, "Excluir")) { try { const r = await del("/api/ambulancias/" + encodeURIComponent(b.dataset.d)); toast("Ambulância " + r.resultado + "."); this.refresh(); } catch (e) { toast(e.message, "err"); } } });
    },
  };
  function form(a) {
    const edit = !!a, self = OV.views.ambulancias;
    modal(edit ? `Editar ${a.codigo}` : "Nova ambulância", `<div class="form-grid">${field("aCod", "Identificador digital", a?.codigo, edit ? "disabled" : 'placeholder="AMB-04" maxlength="20"')}${field("aNome", "Nome", a?.nome, 'maxlength="60"')}${field("aPlaca", "Placa", a?.placa, 'maxlength="10"')}
      <div class="field"><label for="aTipo">Tipo</label><select id="aTipo">${["USA", "USB", "MOTO", "OUTRO"].map(t => `<option ${a?.tipo === t ? "selected" : ""}>${t}</option>`).join("")}</select></div>
      ${field("aPin", edit ? "Novo PIN (opcional)" : "PIN da equipe (4 a 8 dígitos)", "", 'type="password" inputmode="numeric" maxlength="8" autocomplete="new-password"')}</div>
      <p class="muted" style="font-size:12.5px">O PIN é guardado apenas como hash. A equipe usa identificador + PIN para abrir o painel da ambulância.</p>`,
      { actions: [{ label: "Cancelar" }, { label: "Salvar", cls: "primary", fn: async () => {
        const body = { codigo: edit ? undefined : V("aCod"), nome: V("aNome"), placa: V("aPlaca"), tipo: V("aTipo"), pin: V("aPin") };
        if (edit) await put("/api/ambulancias/" + encodeURIComponent(a.codigo), body); else await post("/api/ambulancias", body);
        toast("Ambulância salva."); self.refresh(); } }] });
  }

  // ====================================================== ROTAS E SEMÁFOROS
  const R = { tab: "cruz", sems: [] };
  OV.views.rotas = {
    async mount(root) {
      root.innerHTML = head("Rotas e semáforos", "As rotas cadastradas servem como referência para experimentos; a sugestão do atendimento é calculada pelas vias dos semáforos atuais.") +
        `<div class="tabs" id="rtabs"><button data-t="cruz">Cruzamentos</button><button data-t="rotas">Rotas</button><button data-t="locais">Locais</button></div><section class="card" id="rbox"></section>`;
      $("#rtabs").onclick = e => { const b = e.target.closest("button"); if (b) { R.tab = b.dataset.t; this.refresh(); } };
      await this.refresh();
    },
    async refresh() {
      await OV.reloadRefs(); R.sems = await get("/api/semaforos");
      $$("#rtabs button").forEach(b => b.classList.toggle("on", b.dataset.t === R.tab));
      ({ cruz: tabCruz, rotas: tabRotas, locais: tabLocais })[R.tab]();
    },
  };
  const reload = () => OV.views.rotas.refresh();
  function tabCruz() {
    $("#rbox").innerHTML = `<header><h2>${icon("light")} Cruzamentos (${R.sems.length})</h2><button class="btn primary" id="n">${icon("plus", 16)} Novo cruzamento</button></header>
      <div class="table-wrap"><table><thead><tr><th>ID</th><th>Vias (principal / transversal)</th><th>Posição</th><th>Verde P / T</th><th>Amarelo</th><th>Entrelinha</th><th>V. mín.</th><th>Ciclo</th><th></th></tr></thead><tbody>${R.sems.map(s => `<tr>
        <td><b>${esc(s.id)}</b>${demoTag(s)}</td><td>${esc(s.via_principal)} / ${esc(s.via_transversal)}</td><td class="mono" style="font-size:12px">${num(s.lat, 5)}, ${num(s.lon, 5)}</td>
        <td>${num(s.verde_principal_s, 0)} / ${num(s.verde_transversal_s, 0)} s</td><td>${num(s.amarelo_s, 0)} s</td><td>${num(s.entrelinha_s, 0)} s</td><td>${num(s.verde_minimo_s, 0)} s</td>
        <td>${num(s.verde_principal_s + s.verde_transversal_s + 2 * (s.amarelo_s + s.entrelinha_s), 0)} s</td>
        <td class="nowrap"><button class="btn sm" data-e="${esc(s.id)}" aria-label="Editar semáforo ${esc(s.id)}">${icon("edit", 14)}</button> <button class="btn sm danger" data-d="${esc(s.id)}" aria-label="Excluir semáforo ${esc(s.id)}">${icon("trash", 14)}</button></td></tr>`).join("")}</tbody></table></div>
      <p class="muted" style="font-size:12.5px">Novos tempos entram em vigor no início do próximo ciclo (um amarelo em andamento nunca é encurtado).</p>`;
    $("#n").onclick = () => semForm(); $$("[data-e]").forEach(b => b.onclick = () => semForm(R.sems.find(s => s.id === b.dataset.e)));
    $$("[data-d]").forEach(b => b.onclick = async () => { if (await confirmBox(`Excluir o cruzamento ${b.dataset.d}?`, "Excluir")) { try { await del("/api/semaforos/" + b.dataset.d); toast("Cruzamento excluído."); reload(); } catch (e) { toast(e.message, "err"); } } });
  }
  function semForm(s) {
    const e = !!s, T = [["verde_principal_s", "Verde principal (s)", 25], ["verde_transversal_s", "Verde transversal (s)", 18], ["amarelo_s", "Amarelo (s)", 3], ["entrelinha_s", "Entrelinha / todos vermelhos (s)", 2], ["verde_minimo_s", "Verde mínimo (s)", 8], ["retencao_max_s", "Retenção máxima (s)", 45], ["deslocamento_s", "Deslocamento do ciclo (s)", 0]];
    const mm = modal(e ? `Editar ${s.id}` : "Novo cruzamento", `<div class="form-grid">${field("sNome", "Nome", s?.nome || "", 'maxlength="40"')}${field("sLat", "Latitude", s?.lat ?? "-31.3300", 'type="number" step="0.00001"')}${field("sLon", "Longitude", s?.lon ?? "-54.1100", 'type="number" step="0.00001"')}
      ${field("sVp", "Via principal", s?.via_principal || "", 'maxlength="60"')}${field("sVt", "Via transversal", s?.via_transversal || "", 'maxlength="60"')}</div>
      <div class="form-grid" style="margin-top:12px"><div class="field"><label for="sGeo">Origem da localização</label><select id="sGeo"><option value="FICTICIO" ${!s || s.georef === "FICTICIO" ? "selected" : ""}>Fictícia (demonstração)</option><option value="APROXIMADO" ${s?.georef === "APROXIMADO" ? "selected" : ""}>Aproximada — referência pública</option><option value="REAL" ${s?.georef === "REAL" ? "selected" : ""}>Real — conferida no mapa</option></select></div><div class="field" style="justify-content:flex-end"><button class="btn" type="button" id="sPick">Escolher no mapa</button></div></div>
      <p class="muted" style="font-size:12.5px;margin:6px 0 0">Marque “Real” somente depois de conferir, no mapa, que o ponto está sobre o cruzamento verdadeiro.</p><h3 style="margin:14px 0 8px">Tempos das fases</h3>
      <div class="form-grid">${T.map(([k, l, d]) => field("t_" + k, l, s ? s[k] : d, 'type="number" step="0.5" min="0"')).join("")}</div>
      <p class="muted" style="font-size:12.5px">Regras: amarelo 2–6 s; entrelinha 1–5 s; verde mínimo ≥ 4 s e ≤ verdes normais; retenção máxima ≥ verdes normais.</p>`, { wide: true, actions: [{ label: "Cancelar" }, { label: "Salvar", cls: "primary", fn: async () => {
        const b = { nome: V("sNome") || undefined, lat: +V("sLat"), lon: +V("sLon"), via_principal: V("sVp") || undefined, via_transversal: V("sVt") || undefined, georef: V("sGeo") }; T.forEach(([k]) => b[k] = +V("t_" + k));
        if (e) await put("/api/semaforos/" + s.id, b); else await post("/api/semaforos", b); toast("Cruzamento salvo."); reload(); } }] });
    $("#sPick", mm.el).onclick = async () => { const r = await OV.pickOnMap(+V("sLat"), +V("sLon")); if (r) { $("#sLat").value = r.lat; $("#sLon").value = r.lon; } };
  }
  function tabLocais() {
    const L = A().locais;
    $("#rbox").innerHTML = `<header><h2>${icon("flag")} Locais (base, chamados e hospitais)</h2><button class="btn primary" id="n">${icon("plus", 16)} Novo local</button></header>
      <div class="table-wrap"><table><thead><tr><th>ID</th><th>Nome</th><th>Tipo</th><th>Posição</th><th></th></tr></thead><tbody>${L.map(l => `<tr><td><b>${esc(l.id)}</b>${demoTag(l)}</td><td>${esc(l.nome)}</td><td>${esc(l.tipo)}</td><td class="mono" style="font-size:12px">${num(l.lat, 5)}, ${num(l.lon, 5)}</td>
        <td class="nowrap"><button class="btn sm" data-e="${esc(l.id)}" aria-label="Editar local ${esc(l.nome || l.id)}">${icon("edit", 14)}</button> <button class="btn sm danger" data-d="${esc(l.id)}" aria-label="Excluir local ${esc(l.nome || l.id)}">${icon("trash", 14)}</button></td></tr>`).join("")}</tbody></table></div>`;
    const f = l => { const mm = modal(l ? `Editar ${l.id}` : "Novo local", `<div class="form-grid">${field("lId", "Identificador", l?.id, l ? "disabled" : 'maxlength="20"')}${field("lNome", "Nome", l?.nome)}
      <div class="field"><label>Tipo</label><select id="lTipo">${["BASE", "HOSPITAL", "OCORRENCIA", "PONTO"].map(t => `<option ${l?.tipo === t ? "selected" : ""}>${t}</option>`).join("")}</select></div>
      ${field("lLat", "Latitude", l?.lat ?? "-31.33", 'type="number" step="0.00001"')}${field("lLon", "Longitude", l?.lon ?? "-54.11", 'type="number" step="0.00001"')}
      <div class="field"><label for="lGeo">Origem da localização</label><select id="lGeo"><option value="FICTICIO" ${!l || l.georef === "FICTICIO" ? "selected" : ""}>Fictícia (demonstração)</option><option value="APROXIMADO" ${l?.georef === "APROXIMADO" ? "selected" : ""}>Aproximada — referência pública</option><option value="REAL" ${l?.georef === "REAL" ? "selected" : ""}>Real — conferida no mapa</option></select></div>
      <div class="field" style="justify-content:flex-end"><button class="btn" type="button" id="lPick">Escolher no mapa</button></div></div>`,
      { actions: [{ label: "Cancelar" }, { label: "Salvar", cls: "primary", fn: async () => { const b = { id: V("lId"), nome: V("lNome"), tipo: V("lTipo"), lat: +V("lLat"), lon: +V("lLon"), georef: V("lGeo") }; if (l) await put("/api/locais/" + l.id, b); else await post("/api/locais", b); toast("Local salvo."); reload(); } }] });
      $("#lPick", mm.el).onclick = async () => { const r = await OV.pickOnMap(+V("lLat"), +V("lLon")); if (r) { $("#lLat").value = r.lat; $("#lLon").value = r.lon; } }; };
    $("#n").onclick = () => f(); $$("[data-e]").forEach(b => b.onclick = () => f(L.find(l => l.id === b.dataset.e)));
    $$("[data-d]").forEach(b => b.onclick = async () => { if (await confirmBox(`Excluir o local ${b.dataset.d}?`, "Excluir")) { try { await del("/api/locais/" + b.dataset.d); toast("Local excluído."); reload(); } catch (e) { toast(e.message, "err"); } } });
  }
  function tabRotas() {
    const rs = A().rotas;
    $("#rbox").innerHTML = `<header><h2>${icon("route")} Rotas (${rs.length})</h2><button class="btn primary" id="n">${icon("plus", 16)} Nova rota</button></header>
      <div class="table-wrap"><table><thead><tr><th>ID</th><th>Nome</th><th>Origem → Destino</th><th>Cruzamentos</th><th>Distância</th><th></th></tr></thead><tbody>${rs.map(r => `<tr><td><b>${esc(r.id)}</b>${demoTag(r)}</td><td>${esc(r.nome)}</td><td>${esc(r.origem.nome)} → ${esc(r.destino.nome)}</td>
        <td>${r.paradas.map(p => `<span class="chip ${p.via === "PRINCIPAL" ? "green" : "amber"}">${esc(p.semaforo_id)}</span>`).join(" ")}</td><td>${dist(r.distancia_total_m)}</td>
        <td class="nowrap"><button class="btn sm" data-e="${esc(r.id)}" aria-label="Editar rota ${esc(r.nome || r.id)}">${icon("edit", 14)}</button> <button class="btn sm danger" data-d="${esc(r.id)}" aria-label="Excluir rota ${esc(r.nome || r.id)}">${icon("trash", 14)}</button></td></tr>`).join("")}</tbody></table></div>
      <p class="muted" style="font-size:12.5px"><span class="chip green">verde</span> = a rota chega ao cruzamento pela via principal · <span class="chip amber">âmbar</span> = pela via transversal.</p>`;
    $("#n").onclick = () => rotaForm(); $$("[data-e]").forEach(b => b.onclick = () => rotaForm(rs.find(r => r.id === b.dataset.e)));
    $$("[data-d]").forEach(b => b.onclick = async () => { if (await confirmBox(`Excluir a rota ${b.dataset.d}?`, "Excluir")) { try { const r = await del("/api/rotas/" + b.dataset.d); toast("Rota " + r.resultado + "."); reload(); } catch (e) { toast(e.message, "err"); } } });
  }
  const hav = (a, b) => { const r = Math.PI / 180, dl = (b[0] - a[0]) * r, dn = (b[1] - a[1]) * r, x = Math.sin(dl / 2) ** 2 + Math.cos(a[0] * r) * Math.cos(b[0] * r) * Math.sin(dn / 2) ** 2; return 2 * 6371000 * Math.asin(Math.sqrt(x)); };
  function rotaForm(r) {
    const e = !!r, L = A().locais; let stops = r ? r.paradas.map(p => ({ semaforo_id: p.semaforo_id, via: p.via, d: p.distancia_anterior_m })) : [{ semaforo_id: R.sems[0]?.id, via: "PRINCIPAL", d: 300 }];
    const lo = (id, sel) => `<select id="${id}">${L.map(l => `<option value="${esc(l.id)}" ${l.id === sel ? "selected" : ""}>${esc(l.nome)}</option>`).join("")}</select>`;
    modal(e ? `Editar rota ${r.id}` : "Nova rota", `<div class="form-grid">${field("rId", "Identificador", r?.id, e ? "disabled" : 'maxlength="20" placeholder="ROTA_D"')}${field("rNome", "Nome", r?.nome)}
      <div class="field"><label>Origem</label>${lo("rO", r?.origem_id)}</div><div class="field"><label>Destino</label>${lo("rD", r?.destino_id || L[1]?.id)}</div></div>
      <h3 style="margin:14px 0 8px">Cruzamentos em ordem de passagem</h3><div id="stops"></div>
      <div class="row"><button class="btn sm" id="addStop">${icon("plus", 14)} Adicionar cruzamento</button><button class="btn sm" id="sug">Sugerir distâncias pelo mapa</button><div class="grow"></div>
      <div class="field" style="width:170px"><label>Último cruzamento → destino (m)</label><input id="rFim" type="number" min="0" value="${r?.distancia_final_m ?? 250}"></div></div><p id="rTot" class="muted" style="margin-top:10px"></p><p class="muted" style="font-size:12.5px">A rota é SIMULADA: o veículo é movido pelo simulador ao longo de segmentos retos entre os pontos. Ela só é exibida como “real” quando origem, destino e todos os cruzamentos têm posição real conferida (Locais e Cruzamentos).</p>`, { wide: true,
      actions: [{ label: "Cancelar" }, { label: "Salvar rota", cls: "primary", fn: async () => {
        const b = { id: e ? undefined : V("rId"), nome: V("rNome"), origem_id: V("rO"), destino_id: V("rD"), distancia_final_m: +V("rFim"), paradas: stops.map(s => ({ semaforo_id: s.semaforo_id, via: s.via, distancia_anterior_m: +s.d })) };
        if (e) await put("/api/rotas/" + r.id, b); else await post("/api/rotas", b); toast("Rota salva."); reload(); } }] });
    const draw = () => {
      $("#stops").innerHTML = stops.map((s, i) => `<div class="stop-row"><b>${i + 1}</b><select data-k="semaforo_id" data-i="${i}">${R.sems.map(x => `<option ${x.id === s.semaforo_id ? "selected" : ""}>${esc(x.id)}</option>`).join("")}</select>
        <select data-k="via" data-i="${i}"><option value="PRINCIPAL" ${s.via === "PRINCIPAL" ? "selected" : ""}>chega pela principal</option><option value="TRANSVERSAL" ${s.via === "TRANSVERSAL" ? "selected" : ""}>chega pela transversal</option></select>
        <input type="number" min="10" data-k="d" data-i="${i}" value="${s.d}" title="Distância desde o ponto anterior (m)" aria-label="Distância anterior (m)"><span class="nowrap"><button class="btn sm icon" data-m="up" data-i="${i}" aria-label="Subir">${icon("up", 14)}</button><button class="btn sm icon" data-m="rm" data-i="${i}" aria-label="Remover">${icon("trash", 14)}</button></span></div>`).join("");
      $$("#stops [data-k]").forEach(el => el.onchange = () => { stops[+el.dataset.i][el.dataset.k] = el.value; tot(); });
      $$("#stops [data-m]").forEach(b => b.onclick = () => { const i = +b.dataset.i; if (b.dataset.m === "rm") stops.splice(i, 1); else if (i > 0) [stops[i - 1], stops[i]] = [stops[i], stops[i - 1]]; draw(); });
      tot();
    };
    const tot = () => { $("#rTot").textContent = `Distância total: ${dist(stops.reduce((a, s) => a + (+s.d || 0), 0) + (+V("rFim") || 0))} · ${stops.length} cruzamento(s)`; };
    $("#addStop").onclick = () => { stops.push({ semaforo_id: R.sems[0]?.id, via: "PRINCIPAL", d: 300 }); draw(); }; $("#rFim").oninput = tot;
    $("#sug").onclick = () => { const o = L.find(l => l.id === V("rO")), d = L.find(l => l.id === V("rD")); let prev = [o.lat, o.lon];
      stops.forEach(s => { const x = R.sems.find(q => q.id === s.semaforo_id); s.d = Math.max(10, Math.round(hav(prev, [x.lat, x.lon]) / 5) * 5); prev = [x.lat, x.lon]; });
      $("#rFim").value = Math.round(hav(prev, [d.lat, d.lon]) / 5) * 5; draw(); toast("Distâncias em linha reta calculadas pelas coordenadas. Ajuste se a rua for sinuosa."); };
    draw();
  }

  // ============================================================== HISTÓRICO
  OV.views.historico = {
    async mount(root) {
      root.innerHTML = head("Histórico de atendimentos", "Todos os atendimentos simulados, com posição, velocidade, ETAs, passagens e eventos.") + `<section class="card">
        <div class="filters" id="hf"><select id="hAmb"><option value="">Todas as ambulâncias</option>${A().ambs.map(a => `<option>${esc(a.codigo)}</option>`).join("")}</select>
        <select id="hSt"><option value="">Todos os status</option><option value="CONCLUIDO">Concluído</option><option value="INTERROMPIDO">Interrompido</option><option value="EM_ANDAMENTO">Em andamento</option></select>
        <select id="hCen"><option value="">Todos os cenários</option><option value="COM_ONDA_VERDE">COM onda verde</option><option value="SEM_ONDA_VERDE">SEM onda verde</option></select>
        <select id="hOri"><option value="SIMULACAO">Simulação ao vivo</option><option value="EXPERIMENTO">Experimentos</option><option value="">Todas as origens</option></select>
        <input id="hDe" type="date" aria-label="De"><input id="hAte" type="date" aria-label="Até"></div><div class="table-wrap" id="ht"></div></section>`;
      $$("#hf select,#hf input").forEach(i => i.onchange = () => this.load()); await this.load();
    },
    async load() {
      const q = new URLSearchParams({ limite: 300, origem_dado: V("hOri") }); [["ambulancia", "hAmb"], ["status", "hSt"], ["cenario", "hCen"], ["de", "hDe"], ["ate", "hAte"]].forEach(([k, id]) => V(id) && q.set(k, V(id)));
      const rows = await get("/api/atendimentos?" + q);
      $("#ht").innerHTML = rows.length ? `<table><thead><tr><th>Nº</th><th>Início</th><th>Ambulância</th><th>Rota</th><th>Cenário</th><th>Status</th><th>Duração</th><th>Paradas</th><th>Ondas</th><th></th></tr></thead><tbody>${rows.map(a => `<tr>
        <td><b>${OV.atNum(a.id)}</b></td><td class="nowrap">${esc(a.inicio)}</td><td>${esc(a.ambulancia)}</td><td>${esc(a.rota_nome || a.rota_id)}</td>
        <td><span class="chip ${a.cenario === "COM_ONDA_VERDE" ? "green" : "gray"}">${OV.CEN[a.cenario]}</span></td><td><span class="chip ${a.status === "CONCLUIDO" ? "green" : a.status === "INTERROMPIDO" ? "red" : "amber"}">${OV.STATUS[a.status]}</span></td>
        <td>${a.duracao_s == null ? "—" : dur(a.duracao_s)}</td><td>${a.numero_paradas ?? "—"}</td><td>${a.status === "EM_ANDAMENTO" ? "—" : a.ondas_cumpridas + "/" + a.passagens_total}</td>
        <td><button class="btn sm" data-v="${a.id}">${icon("eye", 14)} Detalhes</button></td></tr>`).join("")}</tbody></table>` : `<div class="empty">Nenhum atendimento encontrado. Inicie um na central ou rode um experimento em Resultados.</div>`;
      $$("[data-v]").forEach(b => b.onclick = () => detail(+b.dataset.v));
    },
  };
  async function detail(id) {
    const d = await get("/api/atendimentos/" + id), a = d.atendimento;
    const m = modal(`${OV.atNum(id)} · ${a.ambulancia}`, `<div class="row" style="margin-bottom:10px"><span class="chip ${a.cenario === "COM_ONDA_VERDE" ? "green" : "gray"}">${OV.CEN[a.cenario]}</span><span class="chip">${OV.STATUS[a.status]}</span><span class="chip blue">${a.origem_dado === "EXPERIMENTO" ? "Experimento" : "Simulação ao vivo"}</span><span class="muted">${esc(a.origem_nome)} → ${esc(a.destino_nome)} · ${esc(a.rota_nome)}</span></div>
      <div class="mini" style="grid-template-columns:repeat(auto-fit,minmax(110px,1fr));margin-bottom:12px"><div><b>${dur(a.duracao_s)}</b><span>duração</span></div><div><b>${dist(a.distancia_total_m)}</b><span>distância</span></div><div><b>${num(a.tempo_parado_s, 0)} s</b><span>parado</span></div><div><b>${a.numero_paradas ?? 0}</b><span>paradas</span></div><div><b>${a.ondas_cumpridas}/${a.passagens_total}</b><span>ondas cumpridas</span></div><div><b>${a.janelas_perdidas}</b><span>janelas perdidas</span></div><div><b>${secs(a.erro_eta_abs_medio_s)}</b><span>erro médio ETA</span></div></div>
      <div class="grid charts"><div class="chart-box"><canvas id="cV"></canvas></div><div class="chart-box"><canvas id="cP"></canvas></div></div>
      <h3 style="margin:14px 0 6px">Passagens pelos cruzamentos</h3><div class="table-wrap">${d.passagens.length ? `<table><thead><tr><th>Semáforo</th><th>t</th><th>ETA previsto</th><th>ETA real</th><th>Erro</th><th>Luz</th><th>Onda</th><th>Espera</th></tr></thead><tbody>${d.passagens.map(p => `<tr><td><b>${esc(p.semaforo_id)}</b></td><td>${dur(p.t_s)}</td><td>${secs(p.eta_previsto_s)}</td><td>${secs(p.eta_real_s)}</td><td>${p.erro_s == null ? "—" : (p.erro_s > 0 ? "+" : "") + num(p.erro_s, 2) + " s"}</td><td><span class="chip ${p.luz_na_passagem === "VERDE" ? "green" : "amber"}">${OV.LIGHT_PT[p.luz_na_passagem]}</span></td><td>${p.onda_cumprida ? '<span class="chip green">cumprida</span>' : '<span class="chip red">não</span>'}${p.janela_perdida ? ' <span class="chip amber">janela perdida</span>' : ""}</td><td>${secs(p.espera_s)}</td></tr>`).join("")}</tbody></table>` : '<div class="empty">Sem passagens.</div>'}</div>
      ${d.eventos.length ? `<h3 style="margin:14px 0 6px">Eventos do atendimento (${d.eventos.length})</h3><div class="ev-list" style="max-height:240px">${d.eventos.slice().reverse().map(e => OV.evHTML({ ...e, atendimento_id: null })).join("")}</div>` : ""}`,
      { wide: true, actions: [{ label: "Fechar" }, { label: "Baixar CSV", fn: () => { location.href = `/api/relatorios/atendimento/${id}.csv`; return false; } }, { label: "Baixar PDF", cls: "primary", fn: () => { location.href = `/api/relatorios/atendimento/${id}.pdf`; return false; } }] });
    const tel = d.telemetria;
    mkChart($("#cV", m.el), { type: "line", data: { datasets: [{ label: "Velocidade (km/h)", data: tel.map(t => ({ x: t.t_s, y: t.velocidade_mps * 3.6 })), borderColor: GREEN, backgroundColor: "rgba(22,163,74,.12)", fill: true, pointRadius: 0, tension: .25 }] }, options: { maintainAspectRatio: false, parsing: false, scales: { x: { type: "linear", title: { display: true, text: "Tempo (s)" } }, y: { beginAtZero: true } }, plugins: { title: { display: true, text: "Velocidade × tempo (paradas = vales)" } } } });
    mkChart($("#cP", m.el), { type: "line", data: { datasets: [{ label: "Posição (m)", data: tel.map(t => ({ x: t.t_s, y: t.posicao_m })), borderColor: "#2563eb", pointRadius: 0, stepped: false }, ...d.passagens.map(p => ({ label: p.semaforo_id, data: [{ x: p.t_s, y: tel.length ? (tel.reduce((b, t) => Math.abs(t.t_s - p.t_s) < Math.abs(b.t_s - p.t_s) ? t : b).posicao_m) : 0 }], showLine: false, pointRadius: 6, pointBackgroundColor: p.onda_cumprida ? GREEN : AMBER, borderColor: "#fff" }))] }, options: { maintainAspectRatio: false, parsing: false, scales: { x: { type: "linear", title: { display: true, text: "Tempo (s)" } }, y: { title: { display: true, text: "m" } } }, plugins: { legend: { display: false }, title: { display: true, text: "Posição × tempo (pontos = cruzamentos)" } } } });
  }

  // ============================================================= RESULTADOS
  const X = { sel: null, timer: null };
  OV.views.resultados = {
    async mount(root) {
      root.innerHTML = head("Resultados e estatísticas", "Comparação SEM × COM onda verde, calculada apenas de simulações realmente executadas.", `<a class="btn" href="/api/relatorios/geral.csv?origem_dado=SIMULACAO">${icon("down", 15)} CSV (ao vivo)</a><a class="btn" href="/api/relatorios/geral.pdf?origem_dado=SIMULACAO">${icon("down", 15)} PDF (ao vivo)</a>`) + `
      <section class="card"><header><h2>${icon("bolt")} Experimento comparativo (pareado)</h2></header>
        <p class="muted" style="margin-top:-4px">Para cada repetição, sorteia a fase inicial dos semáforos e executa a mesma rota duas vezes — SEM e COM onda verde — a partir do mesmo estado inicial. Roda em tempo simulado acelerado, com o mesmo código do modo ao vivo.</p>
        <div class="form-grid"><div class="field"><label for="xR">Rota</label><select id="xR">${A().rotas.map(r => `<option value="${esc(r.id)}">${esc(r.id)} — ${esc(r.nome)}</option>`).join("")}</select></div>${field("xN", "Repetições", 10, 'type="number" min="1" max="100"')}${field("xS", "Semente", 2026, 'type="number"')}${field("xV", "Velocidade-alvo (km/h)", 60, 'type="number" min="10" max="90"')}
          <div class="field" style="justify-content:flex-end"><button class="btn primary" id="xGo">${icon("play", 15)} Executar experimento</button></div></div><div id="xProg" class="hide" style="margin-top:12px"><div class="progress"><i id="xBar"></i></div><div class="muted" id="xTxt" style="margin-top:6px"></div></div></section>
      <section class="card"><header><h2>Experimentos executados</h2></header><div class="table-wrap" id="xList"></div></section>
      <div id="xDetail"></div><section class="card" id="liveCmp"></section>`;
      $("#xGo").onclick = () => this.run(); await this.list(); await this.live();
      if (!X.sel) { const first = (await get("/api/experimentos")).find(e => e.status === "CONCLUIDO"); if (first) this.show(first.id); }
      else this.show(X.sel);
    },
    unmount() { killCharts(); clearInterval(X.timer); },
    async run() {
      const b = $("#xGo"); b.disabled = true;
      try { const r = await post("/api/experimentos", { rota_id: V("xR"), repeticoes: +V("xN"), semente: +V("xS"), velocidade_kmh: +V("xV") }); $("#xProg").classList.remove("hide"); this.poll(r.id); } catch (e) { toast(e.message, "err"); b.disabled = false; }
    },
    poll(id) {
      clearInterval(X.timer); X.timer = setInterval(async () => {
        try { const e = (await get("/api/experimentos")).find(x => x.id === id); if (!e) return; $("#xBar").style.width = (100 * e.progresso / e.repeticoes) + "%"; $("#xTxt").textContent = `Repetição ${e.progresso} de ${e.repeticoes}…`;
          if (e.status !== "EXECUTANDO") { clearInterval(X.timer); $("#xGo").disabled = false; $("#xProg").classList.add("hide"); await this.list(); if (e.status === "CONCLUIDO") { toast("Experimento concluído."); this.show(id); this.live(); } else toast("O experimento falhou: " + (e.resumo?.erro || ""), "err"); } } catch (x) { /* tenta de novo */ }
      }, 600);
    },
    async list() {
      const rows = await get("/api/experimentos");
      $("#xList").innerHTML = rows.length ? `<table><thead><tr><th>#</th><th>Criado</th><th>Rota</th><th>Rep.</th><th>Semente</th><th>Status</th><th>Tempo SEM → COM</th><th>Redução</th><th></th></tr></thead><tbody>${rows.map(e => `<tr><td><b>${e.id}</b></td><td>${esc(e.criado_em)}</td><td>${esc(e.rota_id)}</td><td>${e.repeticoes}</td><td>${e.semente}</td>
        <td><span class="chip ${e.status === "CONCLUIDO" ? "green" : e.status === "FALHOU" ? "red" : "amber"}">${esc(e.status)}</span></td><td>${e.resumo && e.resumo.tempo_sem_s ? `${dur(e.resumo.tempo_sem_s)} → ${dur(e.resumo.tempo_com_s)}` : "—"}</td><td class="good">${e.resumo ? pct(e.resumo.reducao_percentual) : "—"}</td>
        <td><button class="btn sm" data-x="${e.id}" ${e.status !== "CONCLUIDO" ? "disabled" : ""}>${icon("chart", 14)} Ver</button></td></tr>`).join("")}</tbody></table>` : `<div class="empty">Nenhum experimento ainda. Execute um acima.</div>`;
      $$("[data-x]").forEach(b => b.onclick = () => { this.show(+b.dataset.x); $("#xDetail").scrollIntoView({ behavior: "smooth" }); });
    },
    async show(id) {
      X.sel = id; killCharts(); const d = await get("/api/experimentos/" + id), c = d.comparacao, a = c.sem_onda_verde, b = c.com_onda_verde, box = $("#xDetail"); if (!box) return;
      if (!a || !b) { box.innerHTML = `<section class="card"><div class="empty">O experimento #${id} não tem atendimentos concluídos.</div></section>`; return; }
      const e = d.experimento;
      box.innerHTML = `<section class="card"><header><h2>${icon("chart")} Experimento #${id} — ${esc(e.rota_id)} · ${e.repeticoes} repetições · ${num(e.velocidade_kmh, 0)} km/h</h2><div class="row"><a class="btn sm" href="/api/relatorios/experimento/${id}.csv">${icon("down", 14)} CSV</a><a class="btn sm primary" href="/api/relatorios/experimento/${id}.pdf">${icon("down", 14)} PDF</a></div></header>
        <div class="grid kpis" style="margin-bottom:14px"><div class="card kpi green"><div class="l">Redução do tempo</div><div class="v">${pct(c.reducao_percentual)}</div><div class="s">${num(c.reducao_tempo_s, 1)} s a menos em média</div></div>
          <div class="card kpi"><div class="l">Tempo médio</div><div class="v" style="font-size:22px">${dur(a.tempo_medio_s)} → ${dur(b.tempo_medio_s)}</div><div class="s">SEM → COM onda verde</div></div>
          <div class="card kpi"><div class="l">Onda cumprida</div><div class="v">${b.ondas_cumpridas}/${b.passagens}</div><div class="s">COM: ${pct(b.ondas_cumpridas_pct)} · SEM: ${pct(a.ondas_cumpridas_pct)}</div></div>
          <div class="card kpi ${b.janelas_perdidas ? "red" : ""}"><div class="l">Janelas perdidas</div><div class="v">${b.janelas_perdidas}</div><div class="s">COM onda verde</div></div>
          <div class="card kpi"><div class="l">Erro médio do ETA</div><div class="v" style="font-size:22px">${secs(c.com_onda_verde_eta.erro_absoluto_medio_s)}</div><div class="s">COM (SEM: ${secs(c.sem_onda_verde_eta.erro_absoluto_medio_s)})</div></div></div>
        <div class="cmp"><div class="h">Indicador</div><div class="h">A · SEM</div><div class="h">B · COM</div><div class="h">Diferença</div>${[
          ["Tempo total de deslocamento (médio)", a.tempo_medio_s, b.tempo_medio_s, "s", 1], ["Tempo total parado (médio)", a.tempo_parado_medio_s, b.tempo_parado_medio_s, "s", 1], ["Paradas por atendimento", a.paradas_media, b.paradas_media, "", 2],
          ["Espera média por parada", a.espera_media_por_parada_s, b.espera_media_por_parada_s, "s", 1], ["Espera média por cruzamento", a.espera_media_por_cruzamento_s, b.espera_media_por_cruzamento_s, "s", 1], ["Velocidade média", a.velocidade_media_kmh, b.velocidade_media_kmh, "km/h", 1],
          ["Cruzamentos com onda cumprida", a.ondas_cumpridas_pct, b.ondas_cumpridas_pct, "%", 1], ["Erro médio do ETA (com sinal)", c.sem_onda_verde_eta.erro_medio_s, c.com_onda_verde_eta.erro_medio_s, "s", 2]].map(([l, x, y, u, dd]) => `<div>${l}</div><div>${num(x, dd)} ${u}</div><div>${num(y, dd)} ${u}</div><div class="${y < x ? (l.includes("onda") || l.includes("Velocidade") ? "bad" : "good") : (l.includes("onda") || l.includes("Velocidade") ? "good" : "bad")}">${y - x > 0 ? "+" : ""}${num(y - x, dd)} ${u}</div>`).join("")}</div>
        <p class="muted" style="font-size:12.5px;margin-top:10px">Redução pareada por repetição: média ${pct(d.reducao_pareada_media_pct)} (desvio ${num(d.reducao_pareada_desvio_pct, 1)}%, mín ${pct(d.reducao_pareada_min_pct)}, máx ${pct(d.reducao_pareada_max_pct)}). ${esc(c.aviso || "")}</p></section>
        <div class="grid charts"><section class="card"><div class="chart-box"><canvas id="g1"></canvas></div></section><section class="card"><div class="chart-box"><canvas id="g2"></canvas></div></section><section class="card"><div class="chart-box"><canvas id="g3"></canvas></div></section><section class="card"><div class="chart-box"><canvas id="g4"></canvas></div></section></div>`;
      const labels = ["SEM onda verde", "COM onda verde"], col = [GRAY, GREEN], opt = (t, extra = {}) => ({ maintainAspectRatio: false, plugins: { legend: { display: false }, title: { display: true, text: t } }, scales: { y: { beginAtZero: true } }, ...extra });
      mkChart($("#g1"), { type: "bar", data: { labels, datasets: [{ data: [a.tempo_medio_s, b.tempo_medio_s], backgroundColor: col }, ] }, options: opt("Tempo médio de deslocamento (s)") });
      mkChart($("#g2"), { type: "bar", data: { labels: ["Tempo parado (s)", "Paradas por atendimento"], datasets: [{ label: "SEM", data: [a.tempo_parado_medio_s, a.paradas_media], backgroundColor: GRAY }, { label: "COM", data: [b.tempo_parado_medio_s, b.paradas_media], backgroundColor: GREEN }] }, options: opt("Paradas e tempo parado", { plugins: { legend: { display: true }, title: { display: true, text: "Paradas e tempo parado" } } }) });
      mkChart($("#g3"), { type: "line", data: { labels: d.repeticoes.map(r => r.repeticao), datasets: [{ label: "SEM", data: d.repeticoes.map(r => r.sem_s), borderColor: GRAY, backgroundColor: GRAY, tension: .2 }, { label: "COM", data: d.repeticoes.map(r => r.com_s), borderColor: GREEN, backgroundColor: GREEN, tension: .2 }] }, options: opt("Tempo por repetição (s) — fases iniciais sorteadas", { plugins: { legend: { display: true }, title: { display: true, text: "Tempo por repetição (s) — fases iniciais sorteadas" } }, scales: { x: { title: { display: true, text: "Repetição" } }, y: { beginAtZero: true } } }) });
      const sids = [...new Set(d.por_semaforo.map(p => p.sid))].sort((x, y) => x.length - y.length || x.localeCompare(y)), pc = (s, cen) => { const r = d.por_semaforo.find(p => p.sid === s && p.cenario === cen); return r ? 100 * r.ok / r.n : 0; };
      mkChart($("#g4"), { type: "bar", data: { labels: sids, datasets: [{ label: "SEM", data: sids.map(s => pc(s, "SEM_ONDA_VERDE")), backgroundColor: GRAY }, { label: "COM", data: sids.map(s => pc(s, "COM_ONDA_VERDE")), backgroundColor: GREEN }] }, options: opt("Onda cumprida por semáforo (%)", { plugins: { legend: { display: true }, title: { display: true, text: "Onda cumprida por semáforo (%)" } }, scales: { y: { beginAtZero: true, max: 100 } } }) });
      box.insertAdjacentHTML("beforeend", `<section class="card" style="margin-top:16px"><header><h2>Repetições</h2></header><div class="table-wrap"><table><thead><tr><th>#</th><th>SEM</th><th>COM</th><th>Redução</th><th>Paradas SEM → COM</th><th>Ondas COM</th><th>Atendimentos</th></tr></thead><tbody>${d.repeticoes.map(r => `<tr><td>${r.repeticao}</td><td>${dur(r.sem_s)}</td><td>${dur(r.com_s)}</td><td class="good">${num(r.reducao_s, 1)} s (${pct(r.reducao_pct)})</td><td>${r.paradas_sem} → ${r.paradas_com}</td><td>${r.ondas_com}/${r.passagens}</td><td><button class="btn sm" data-v="${r.atendimento_sem}">SEM</button> <button class="btn sm" data-v="${r.atendimento_com}">COM</button></td></tr>`).join("")}</tbody></table></div></section>`);
      $$("#xDetail [data-v]").forEach(bn => bn.onclick = () => detail(+bn.dataset.v));
    },
    async live() {
      const m = await get("/api/metricas/painel"), c = m.ao_vivo, el = $("#liveCmp"); if (!el) return;
      el.innerHTML = `<header><h2>${icon("amb")} Atendimentos ao vivo (executados na central)</h2><span class="chip">${m.concluidos_ao_vivo} concluídos · ${m.interrompidos_ao_vivo} interrompidos</span></header>` +
        (c.sem_onda_verde && c.com_onda_verde ? `<div class="grid kpis"><div class="card kpi green"><div class="l">Redução do tempo</div><div class="v">${pct(c.reducao_percentual)}</div><div class="s">${dur(c.sem_onda_verde.tempo_medio_s)} → ${dur(c.com_onda_verde.tempo_medio_s)}</div></div><div class="card kpi"><div class="l">Atendimentos</div><div class="v">${c.sem_onda_verde.atendimentos} + ${c.com_onda_verde.atendimentos}</div><div class="s">SEM + COM</div></div><div class="card kpi"><div class="l">Janelas perdidas</div><div class="v">${c.com_onda_verde.janelas_perdidas}</div><div class="s">COM onda verde</div></div></div><p class="muted" style="font-size:12.5px;margin-top:10px">${esc(c.aviso || "")}</p>`
          : `<div class="empty">Para comparar ao vivo, conclua ao menos um atendimento SEM e um COM onda verde na central. ${c.com_onda_verde ? `Já há ${c.com_onda_verde.atendimentos} COM.` : ""} ${c.sem_onda_verde ? `Já há ${c.sem_onda_verde.atendimentos} SEM.` : ""}</div>`);
    },
  };
})();
