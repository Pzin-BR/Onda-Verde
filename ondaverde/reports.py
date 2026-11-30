# -*- coding: utf-8 -*-
"""Relatórios em CSV (sem dependências) e PDF (reportlab + matplotlib). Todo número vem do banco."""
import csv
import io

from . import metrics

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    HAS_PDF = True
except ImportError:  # pragma: no cover
    HAS_PDF = False

CEN = {"SEM_ONDA_VERDE": "SEM onda verde (A)", "COM_ONDA_VERDE": "COM onda verde (B)"}
GREEN, GRAY = "#1f9d55", "#8a94a0"
ORIGEM = {"SIMULACAO": "SIMULAÇÃO ao vivo", "EXPERIMENTO": "SIMULAÇÃO em experimento (tempo acelerado)"}


def _csv(rows):
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    return "\ufeff" + buf.getvalue()          # BOM: o Excel reconhece UTF-8


def _kv(d, keys):
    return [[label, d.get(k)] for label, k in keys]


def _cmp_rows(c):
    rows = [["Indicador", "A - SEM onda verde", "B - COM onda verde"]]
    a, b = c["sem_onda_verde"] or {}, c["com_onda_verde"] or {}
    for label, k in (("Atendimentos", "atendimentos"), ("Tempo médio de deslocamento (s)", "tempo_medio_s"),
                     ("Desvio padrão (s)", "tempo_desvio_s"), ("Tempo parado médio (s)", "tempo_parado_medio_s"),
                     ("Paradas por atendimento", "paradas_media"), ("Espera média por parada (s)", "espera_media_por_parada_s"),
                     ("Espera média por cruzamento (s)", "espera_media_por_cruzamento_s"),
                     ("Velocidade média (km/h)", "velocidade_media_kmh"), ("Cruzamentos com onda cumprida", "ondas_cumpridas"),
                     ("Onda cumprida (%)", "ondas_cumpridas_pct"), ("Janelas perdidas", "janelas_perdidas")):
        rows.append([label, a.get(k), b.get(k)])
    ea, eb = c["sem_onda_verde_eta"], c["com_onda_verde_eta"]
    rows.append(["Erro médio do ETA (s, com sinal)", ea["erro_medio_s"], eb["erro_medio_s"]])
    rows.append(["Erro absoluto médio do ETA (s)", ea["erro_absoluto_medio_s"], eb["erro_absoluto_medio_s"]])
    return rows


# ------------------------------------------------------------------- CSV
def atendimento_csv(db, aid):
    d = metrics.atendimento_detail(db, aid)
    if not d:
        return None
    a = d["atendimento"]
    rows = [["Relatório de atendimento", f"AT-{aid:05d}"], ["Origem do dado", ORIGEM.get(a["origem_dado"], a["origem_dado"])]]
    rows += _kv(a, [("Ambulância", "ambulancia"), ("Rota", "rota_nome"), ("Origem", "origem_nome"), ("Destino", "destino_nome"),
                    ("Cenário", "cenario"), ("Emergência", "nivel_emergencia"), ("Início", "inicio"), ("Fim", "fim"),
                    ("Status", "status"), ("Distância (m)", "distancia_total_m"), ("Duração (s)", "duracao_s"),
                    ("Tempo parado (s)", "tempo_parado_s"), ("Paradas", "numero_paradas"),
                    ("Velocidade média (m/s)", "velocidade_media_mps"), ("Passagens", "passagens_total"),
                    ("Ondas cumpridas", "ondas_cumpridas"), ("Janelas perdidas", "janelas_perdidas"),
                    ("Erro médio ETA (s)", "erro_eta_medio_s"), ("Erro absoluto médio ETA (s)", "erro_eta_abs_medio_s")])
    rows += [[], ["PASSAGENS"], ["Semáforo", "Instante (s)", "ETA previsto (s)", "ETA real (s)", "Erro (s)", "Luz", "Onda cumprida",
                                 "Parou", "Espera (s)", "Janela perdida"]]
    rows += [[p["semaforo_id"], p["t_s"], p["eta_previsto_s"], p["eta_real_s"], p["erro_s"], p["luz_na_passagem"],
              "SIM" if p["onda_cumprida"] else "NÃO", "SIM" if p["parou"] else "NÃO", p["espera_s"],
              "SIM" if p["janela_perdida"] else "NÃO"] for p in d["passagens"]]
    rows += [[], ["TELEMETRIA"], ["t (s)", "posição (m)", "velocidade (m/s)", "lat", "lon", "próximo semáforo", "ETA próximo (s)"]]
    rows += [[t["t_s"], t["posicao_m"], t["velocidade_mps"], t["lat"], t["lon"], t["proximo_semaforo"], t["eta_proximo_s"]]
             for t in d["telemetria"]]
    rows += [[], ["MUDANÇAS DE FASE (durante o atendimento)"], ["timestamp", "semáforo", "de", "para", "motivo"]]
    rows += [[m["timestamp"], m["semaforo_id"], m["fase_anterior"], m["fase_nova"], m["motivo"]] for m in d["mudancas_fase"]]
    return _csv(rows)


def experimento_csv(db, eid):
    d = metrics.experiment_detail(db, eid)
    if not d:
        return None
    e = d["experimento"]
    rows = [["Relatório de experimento", eid], ["Origem do dado", ORIGEM["EXPERIMENTO"]],
            ["Rota", e["rota_id"]], ["Repetições", e["repeticoes"]], ["Semente", e["semente"]],
            ["Velocidade (km/h)", e["velocidade_kmh"]], ["Status", e["status"]], []]
    rows += _cmp_rows(d["comparacao"])
    rows += [["Redução percentual (médias)", d["comparacao"]["reducao_percentual"]],
             ["Redução pareada média (%)", d["reducao_pareada_media_pct"]],
             ["Desvio padrão da redução (%)", d["reducao_pareada_desvio_pct"]], [],
             ["REPETIÇÕES"], ["#", "SEM (s)", "COM (s)", "Redução (s)", "Redução (%)", "Paradas SEM", "Paradas COM",
                              "Parado SEM (s)", "Parado COM (s)", "Ondas COM", "Passagens", "Janelas perdidas COM"]]
    rows += [[r["repeticao"], r["sem_s"], r["com_s"], r["reducao_s"], r["reducao_pct"], r["paradas_sem"], r["paradas_com"],
              r["parado_sem_s"], r["parado_com_s"], r["ondas_com"], r["passagens"], r["janelas_perdidas_com"]]
             for r in d["repeticoes"]]
    return _csv(rows)


def geral_csv(db, rota=None, origem_dado=None):
    c = metrics.comparison(db, rota, origem_dado)
    rows = [["Relatório geral de resultados"], ["Filtro rota", rota or "todas"], ["Filtro origem", origem_dado or "todas"], []]
    rows += _cmp_rows(c)
    rows += [["Redução percentual", c["reducao_percentual"]], ["Aviso", c["aviso"]], [],
             ["ATENDIMENTOS CONCLUÍDOS"], ["id", "ambulância", "rota", "cenário", "origem", "início", "duração (s)",
                                           "parado (s)", "paradas", "ondas cumpridas", "passagens", "janelas perdidas"]]
    for a in db.list_atendimentos(origem_dado=origem_dado, status="CONCLUIDO", limit=5000):
        if rota and a["rota_id"] != rota:
            continue
        rows.append([a["id"], a["ambulancia"], a["rota_id"], a["cenario"], a["origem_dado"], a["inicio"], a["duracao_s"],
                     a["tempo_parado_s"], a["numero_paradas"], a["ondas_cumpridas"], a["passagens_total"], a["janelas_perdidas"]])
    return _csv(rows)


# ------------------------------------------------------------------- PDF
def _png(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=130, bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    return buf


def _table(data, widths=None):
    t = Table([[("" if c is None else str(c)) for c in r] for r in data], colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#14532d")),
                           ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTSIZE", (0, 0), (-1, -1), 8),
                           ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cbd5e1")),
                           ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f1f5f9")])]))
    return t


def _build(title, subtitle, story_fn):
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm, topMargin=1.5 * cm,
                            bottomMargin=1.5 * cm, title=title)
    st = getSampleStyleSheet()
    story = [Paragraph(title, st["Title"]), Paragraph(subtitle, st["Normal"]), Spacer(1, 10)]
    story_fn(story, st)
    doc.build(story)
    return buf.getvalue()


def _bars(c):
    a, b = c["sem_onda_verde"], c["com_onda_verde"]
    fig, ax = plt.subplots(1, 3, figsize=(9, 2.8))
    for axx, (lab, ka) in zip(ax, (("Tempo médio (s)", "tempo_medio_s"), ("Tempo parado (s)", "tempo_parado_medio_s"),
                                  ("Paradas por atendimento", "paradas_media"))):
        vals = [a[ka], b[ka]]
        axx.bar(["SEM", "COM"], vals, color=[GRAY, GREEN])
        axx.set_title(lab, fontsize=9)
        for i, v in enumerate(vals):
            axx.text(i, v, f"{v:.1f}", ha="center", va="bottom", fontsize=8)
    fig.tight_layout()
    return Image(_png(fig), width=17 * cm, height=5.3 * cm)


def _cmp_story(story, st, c):
    if not (c["sem_onda_verde"] and c["com_onda_verde"]):
        story.append(Paragraph("Não há atendimentos concluídos nos dois cenários para este filtro.", st["Normal"]))
        return
    story.append(_table(_cmp_rows(c), [8 * cm, 4.5 * cm, 4.5 * cm]))
    story.append(Spacer(1, 6))
    story.append(Paragraph(f"<b>Redução do tempo médio:</b> {c['reducao_percentual']}% "
                           f"({c['reducao_tempo_s']} s).", st["Normal"]))
    if c["aviso"]:
        story.append(Paragraph(f"<i>Aviso: {c['aviso']}</i>", st["Normal"]))
    story.append(Spacer(1, 8))
    story.append(_bars(c))


def geral_pdf(db, rota=None, origem_dado=None):
    c = metrics.comparison(db, rota, origem_dado)
    return _build("Onda Verde - Relatório de resultados",
                  f"Rota: {rota or 'todas'} | Origem: {origem_dado or 'todas'} | Dados de SIMULAÇÃO computacional",
                  lambda s, st: _cmp_story(s, st, c))


def experimento_pdf(db, eid):
    d = metrics.experiment_detail(db, eid)
    if not d:
        return None
    e = d["experimento"]

    def story(s, st):
        s.append(Paragraph(f"Rota {e['rota_id']} | {e['repeticoes']} repetições pareadas | semente {e['semente']} | "
                           f"{e['velocidade_kmh']:.0f} km/h", st["Normal"]))
        s.append(Spacer(1, 6))
        _cmp_story(s, st, d["comparacao"])
        if d["repeticoes"]:
            s.append(Spacer(1, 8))
            s.append(Paragraph(f"Redução pareada: média {d['reducao_pareada_media_pct']}% "
                               f"(desvio {d['reducao_pareada_desvio_pct']}%, mín {d['reducao_pareada_min_pct']}%, "
                               f"máx {d['reducao_pareada_max_pct']}%).", st["Normal"]))
            fig, ax = plt.subplots(figsize=(9, 2.8))
            xs = [r["repeticao"] for r in d["repeticoes"]]
            ax.plot(xs, [r["sem_s"] for r in d["repeticoes"]], "o-", color=GRAY, label="SEM onda verde")
            ax.plot(xs, [r["com_s"] for r in d["repeticoes"]], "o-", color=GREEN, label="COM onda verde")
            ax.set_xlabel("Repetição (fases iniciais sorteadas)")
            ax.set_ylabel("Tempo (s)")
            ax.legend(fontsize=8)
            fig.tight_layout()
            s.append(Image(_png(fig), width=17 * cm, height=5.3 * cm))
            s.append(Spacer(1, 8))
            rows = [["#", "SEM (s)", "COM (s)", "Red. (%)", "Par. SEM", "Par. COM", "Ondas COM", "Jan. perd."]]
            rows += [[r["repeticao"], r["sem_s"], r["com_s"], r["reducao_pct"], r["paradas_sem"], r["paradas_com"],
                      f"{r['ondas_com']}/{r['passagens']}", r["janelas_perdidas_com"]] for r in d["repeticoes"][:40]]
            s.append(_table(rows))
    return _build(f"Onda Verde - Experimento #{eid}", "Dados de SIMULAÇÃO computacional (tempo acelerado, mesma lógica do modo ao vivo)", story)


def atendimento_pdf(db, aid):
    d = metrics.atendimento_detail(db, aid)
    if not d:
        return None
    a = d["atendimento"]

    def story(s, st):
        info = [["Campo", "Valor"], ["Ambulância", a["ambulancia"]], ["Rota", a["rota_nome"]],
                ["Origem -> Destino", f"{a['origem_nome']} -> {a['destino_nome']}"], ["Cenário", CEN.get(a["cenario"])],
                ["Status", a["status"]], ["Início / Fim", f"{a['inicio']} / {a['fim']}"],
                ["Duração (s)", a["duracao_s"]], ["Distância (m)", a["distancia_total_m"]],
                ["Tempo parado (s)", a["tempo_parado_s"]], ["Paradas", a["numero_paradas"]],
                ["Ondas cumpridas", f"{a['ondas_cumpridas']}/{a['passagens_total']}"],
                ["Janelas perdidas", a["janelas_perdidas"]], ["Erro médio do ETA (s)", a["erro_eta_medio_s"]]]
        s.append(_table(info, [6 * cm, 11 * cm]))
        if d["telemetria"]:
            fig, ax = plt.subplots(figsize=(9, 2.8))
            ax.plot([t["t_s"] for t in d["telemetria"]], [t["velocidade_mps"] * 3.6 for t in d["telemetria"]], color=GREEN)
            ax.set_xlabel("Tempo (s)")
            ax.set_ylabel("Velocidade (km/h)")
            fig.tight_layout()
            s.append(Spacer(1, 8))
            s.append(Image(_png(fig), width=17 * cm, height=5.3 * cm))
        if d["passagens"]:
            rows = [["Semáforo", "t (s)", "ETA prev.", "ETA real", "Erro", "Luz", "Onda", "Espera (s)"]]
            rows += [[p["semaforo_id"], p["t_s"], p["eta_previsto_s"], p["eta_real_s"], p["erro_s"], p["luz_na_passagem"],
                      "sim" if p["onda_cumprida"] else "não", p["espera_s"]] for p in d["passagens"]]
            s.append(Spacer(1, 8))
            s.append(_table(rows))
    return _build(f"Onda Verde - Atendimento AT-{aid:05d}", f"Dados de {ORIGEM.get(a['origem_dado'], 'SIMULAÇÃO')}", story)
