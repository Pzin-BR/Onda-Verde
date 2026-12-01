/* Tela de login (sem credenciais embutidas: elas ficam no README e só existem em ambiente local). */
"use strict";
(() => {
  const { $ } = OV;
  const tab = a => {
    $("#tAdmin").classList.toggle("on", a); $("#tEquipe").classList.toggle("on", !a);
    $("#tAdmin").setAttribute("aria-pressed", String(a)); $("#tEquipe").setAttribute("aria-pressed", String(!a));
    $("#fAdmin").classList.toggle("hide", !a); $("#fEquipe").classList.toggle("hide", a);
    $("#fAdmin").setAttribute("aria-hidden", String(!a)); $("#fEquipe").setAttribute("aria-hidden", String(a));
  };
  $("#tAdmin").onclick = () => tab(true); $("#tEquipe").onclick = () => tab(false);
  async function go(ev, body, errEl) {
    ev.preventDefault(); errEl.classList.add("hide");
    try { const me = await OV.post("/api/auth/login", body); location.href = me.papel === "EQUIPE" ? "/ambulancia" : "/"; }
    catch (e) { errEl.textContent = e.message; errEl.classList.remove("hide"); }
  }
  $("#fAdmin").onsubmit = e => go(e, { tipo: "ADMIN", usuario: $("#usuario").value, senha: $("#senha").value }, $("#eA"));
  $("#fEquipe").onsubmit = e => go(e, { tipo: "EQUIPE", codigo: $("#codigo").value, pin: $("#pin").value }, $("#eE"));
  OV.get("/api/auth/config").then(c => {
    if (c.demo) { const n = $("#demoNote"); n.textContent = "Ambiente local de DEMONSTRAÇÃO (simulação computacional). As credenciais de demonstração estão no README e não devem ser usadas fora deste computador."; n.classList.remove("hide"); }
  }).catch(() => {});
})();
