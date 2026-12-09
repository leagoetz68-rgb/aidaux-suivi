# reports.py — Génération de rapports PowerPoint avec visuels (charte Aid'aux)

import io
import os
from datetime import datetime

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator

from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR

import database as db

# ── Charte graphique ──
NAVY   = RGBColor(0x00, 0x0F, 0x9F)
TEAL   = RGBColor(0x00, 0xBB, 0xB4)
ORANGE = RGBColor(0xFF, 0x47, 0x13)
RED    = RGBColor(0xC0, 0x39, 0x2B)
AMBER  = RGBColor(0xE6, 0x7E, 0x22)
YELLOW = RGBColor(0xD4, 0xAC, 0x0D)
BLUE   = RGBColor(0x29, 0x80, 0xB9)
DARK   = RGBColor(0x1A, 0x1A, 0x1A)
GREY   = RGBColor(0x6B, 0x72, 0x80)
LIGHT  = RGBColor(0xF4, 0xF6, 0xF9)
WHITE  = RGBColor(0xFF, 0xFF, 0xFF)

# Palette graphiques (charte + alertes adoucies)
C_MANQ  = "#C26259"  # rouge doux (alerte)
C_PART  = "#FF4713"  # orange charte
C_COURT = "#F39C12"  # ambre
C_LONG  = "#000F9F"  # navy charte
C_OK    = "#6FB89B"  # vert doux (sans problème)
C_NA    = "#9AA3AF"  # gris (non renseigné / N/A)

SLIDE_W = Inches(13.333)
SLIDE_H = Inches(7.5)

MOIS_FR = ["janvier","février","mars","avril","mai","juin",
           "juillet","août","septembre","octobre","novembre","décembre"]

BASE = os.path.dirname(os.path.abspath(__file__))
LOGO = os.path.join(BASE, "static", "logo.svg")  # SVG non supporté par pptx → on ignore
LOGO_PNG = os.path.join(BASE, "static", "icon_preview.png")


MOIS_COURTS = ["janv.", "févr.", "mars", "avr.", "mai", "juin",
               "juil.", "août", "sept.", "oct.", "nov.", "déc."]


def mois_court(m):
    y, mo = m.split("-")
    return f"{MOIS_COURTS[int(mo)-1]}\n{y}"


def mois_label(m):
    if not m:
        return ""
    y, mo = m.split("-")
    return f"{MOIS_FR[int(mo)-1]} {y}"


# ─────────────────────────────────────────────────────────
# Graphiques matplotlib → flux PNG
# ─────────────────────────────────────────────────────────

def _fig_to_stream(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=130, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    buf.seek(0)
    return buf


def chart_evolution(evolution, mois_choisi=None):
    labels = [mois_court(e["mois"]) for e in evolution]
    fig, ax = plt.subplots(figsize=(7, 3.4))
    x = range(len(labels))
    bottom = [0] * len(labels)
    na_vals = [e.get("na", 0) for e in evolution]
    ok_vals = [max(0, e["total"] - e["manquees"] - e["partiels"] - e["courtes"] - e["longues"] - e.get("na", 0))
               for e in evolution]
    series = [
        ("Manquées", [e["manquees"] for e in evolution], C_MANQ),
        ("Badgeages partiels", [e["partiels"] for e in evolution], C_PART),
        ("Trop courtes", [e["courtes"] for e in evolution], C_COURT),
        ("Trop longues", [e["longues"] for e in evolution], C_LONG),
        ("Non renseigné", na_vals, C_NA),
        ("Sans problème", ok_vals, C_OK),
    ]
    for name, vals, color in series:
        ax.bar(x, vals, bottom=bottom, label=name, color=color, width=0.6)
        bottom = [b + v for b, v in zip(bottom, vals)]
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels, rotation=0, fontsize=8)
    if mois_choisi:  # mois du rapport surligné
        for i, e in enumerate(evolution):
            if e["mois"] == mois_choisi:
                ax.axvspan(i - 0.45, i + 0.45, color="#E8EAFB", zorder=0)
                ax.get_xticklabels()[i].set_fontweight("bold")
    ax.legend(fontsize=8, loc="lower center", bbox_to_anchor=(0.5, 1.02),
              ncol=3, frameon=False, columnspacing=1.0, handletextpad=0.4)
    ax.spines[["top", "right"]].set_visible(False)
    ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    ax.set_ylabel("Interventions", fontsize=9)
    return _fig_to_stream(fig)


def chart_repartition(stats, legend=False):
    probs = stats["manquees"] + stats["partiels"] + stats["courtes"] + stats["longues"]
    na = stats.get("na", 0)
    ok = max(0, stats.get("total", probs) - probs - na)
    vals = [stats["manquees"], stats["partiels"], stats["courtes"], stats["longues"], na, ok]
    labels = ["Manquées", "Badgeages\npartiels", "Trop courtes", "Trop longues", "Non renseigné", "Sans problème"]
    colors = [C_MANQ, C_PART, C_COURT, C_LONG, C_NA, C_OK]
    # Filtrer les zéros
    data = [(l, v, c) for l, v, c in zip(labels, vals, colors) if v > 0]
    fig, ax = plt.subplots(figsize=(4.4, 4.0) if legend else (5.0, 3.6))
    if data:
        ls, vs, cs = zip(*data)

        def autopct(pct):
            # Masquer le % des parts trop petites (sinon ça se chevauche)
            return f"{pct:.0f}%" if pct >= 4 else ""

        wedges, texts, autotexts = ax.pie(
            vs, colors=cs, autopct=autopct, startangle=90,
            labels=None if legend else ls,
            pctdistance=0.74 if legend else 0.78,
            labeldistance=1.13,
            textprops={"fontsize": 9},
            wedgeprops={"width": 0.45, "edgecolor": "white", "linewidth": 1.5},
        )
        for t in autotexts:
            t.set_color("white"); t.set_fontsize(9.5); t.set_fontweight("bold")

        if legend:
            # Légende sous le donut : nom + nombre (évite tout chevauchement)
            leg = [f"{l.replace(chr(10), ' ')} ({v})" for l, v in zip(ls, vs)]
            ax.legend(wedges, leg, loc="upper center", bbox_to_anchor=(0.5, -0.02),
                      ncol=2, fontsize=8.5, frameon=False, handletextpad=0.5,
                      columnspacing=1.2)
    ax.set_aspect("equal")
    return _fig_to_stream(fig)


def chart_top_intervenants(stats_list, n=10, min_interv=15):
    # On ne classe que les intervenants ayant assez d'interventions (sinon 100% sur 1 = trompeur)
    eligibles = [s for s in stats_list if s["total"] >= min_interv and s["problemes"] > 0]
    eligibles.sort(key=lambda s: s["taux"], reverse=True)
    top = eligibles[:n][::-1]  # plus haut en haut
    noms = [s["intervenant"] for s in top]
    taux = [s["taux"] for s in top]
    fig, ax = plt.subplots(figsize=(7.2, max(3, len(top) * 0.5)))
    bars = ax.barh(noms, taux, color="#000F9F", height=0.62)
    xmax = max(taux) if taux else 100
    for i, s in enumerate(top):
        ax.text(s["taux"] + xmax * 0.01, i, f"{s['taux']}%  ({s['problemes']}/{s['total']})",
                va="center", fontsize=8, color="#1A1A1A")
    ax.set_xlim(0, xmax * 1.18)
    ax.set_xlabel("Taux d'interventions à problèmes", fontsize=9)
    ax.spines[["top", "right"]].set_visible(False)
    ax.tick_params(labelsize=8)
    return _fig_to_stream(fig)


def _taux_mois(e):
    probs = e["manquees"] + e["partiels"] + e["courtes"] + e["longues"]
    return round(probs / e["total"] * 100, 1) if e["total"] else 0


def chart_intervenant_evolution(evolution, mois_choisi=None):
    """Problèmes par mois (barres empilées par type), taux du mois écrit au-dessus.
    Les interventions sans problème ne sont pas dessinées : elles écrasaient tout."""
    fig, ax = plt.subplots(figsize=(7.6, 2.75))
    x = list(range(len(evolution)))
    bas = [0] * len(evolution)
    for nom, cle, couleur in [("Manquées", "manquees", C_MANQ),
                              ("Badgeages partiels", "partiels", C_PART),
                              ("Trop courtes", "courtes", C_COURT),
                              ("Trop longues", "longues", C_LONG)]:
        vals = [e[cle] or 0 for e in evolution]
        ax.bar(x, vals, bottom=bas, label=nom, color=couleur, width=0.62,
               edgecolor="white", linewidth=0.8)
        bas = [b + v for b, v in zip(bas, vals)]
    haut = max(bas + [1])
    for i, e in enumerate(evolution):
        ax.text(i, bas[i] + haut * 0.03, f"{_taux_mois(e):.0f} %".replace(".", ","),
                ha="center", va="bottom", fontsize=8, color="#4B5563")
        if mois_choisi and e["mois"] == mois_choisi:
            ax.axvspan(i - 0.45, i + 0.45, color="#E8EAFB", zorder=0)
    ax.set_xticks(x)
    ax.set_xticklabels([mois_court(e["mois"]) for e in evolution], fontsize=8)
    if mois_choisi:
        for lbl, e in zip(ax.get_xticklabels(), evolution):
            if e["mois"] == mois_choisi:
                lbl.set_fontweight("bold")
    ax.set_ylim(0, haut * 1.2)
    ax.set_xlim(-0.6, max(len(evolution), 6) - 0.4)  # barres de largeur fixe même avec peu de mois
    ax.set_ylabel("Interventions à problème", fontsize=8, color="#6B7280")
    ax.tick_params(axis="y", labelsize=8, colors="#6B7280")
    ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    ax.grid(axis="y", color="#EEF0F4", linewidth=0.8)
    ax.set_axisbelow(True)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.legend(fontsize=7.5, loc="lower center", bbox_to_anchor=(0.5, 1.0),
              ncol=4, frameon=False, columnspacing=1.2, handletextpad=0.4)
    return _fig_to_stream(fig)


# ─────────────────────────────────────────────────────────
# Helpers PPTX
# ─────────────────────────────────────────────────────────

def _add_textbox(slide, left, top, width, height, text, size=18, bold=False,
                 color=DARK, align=PP_ALIGN.LEFT, font="Calibri"):
    box = slide.shapes.add_textbox(left, top, width, height)
    tf = box.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    run.text = text
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    run.font.name = font
    return box


def _add_band(slide, color, top=Inches(0), height=Inches(1.3)):
    band = slide.shapes.add_shape(1, Inches(0), top, SLIDE_W, height)  # rectangle
    band.fill.solid()
    band.fill.fore_color.rgb = color
    band.line.fill.background()
    band.shadow.inherit = False
    return band


def _kpi_box(slide, left, top, value, label, color):
    w, h = Inches(2.7), Inches(1.5)
    card = slide.shapes.add_shape(1, left, top, w, h)
    card.fill.solid(); card.fill.fore_color.rgb = WHITE
    card.line.color.rgb = RGBColor(0xE5, 0xE7, 0xEB); card.line.width = Pt(0.75)
    card.shadow.inherit = False

    tf = card.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p1 = tf.paragraphs[0]; p1.alignment = PP_ALIGN.CENTER
    r1 = p1.add_run(); r1.text = str(value)
    r1.font.size = Pt(34); r1.font.bold = True; r1.font.color.rgb = color
    p2 = tf.add_paragraph(); p2.alignment = PP_ALIGN.CENTER
    r2 = p2.add_run(); r2.text = label
    r2.font.size = Pt(11); r2.font.color.rgb = GREY


def _blank_slide(prs):
    return prs.slides.add_slide(prs.slide_layouts[6])


# ─────────────────────────────────────────────────────────
# Slides
# ─────────────────────────────────────────────────────────

def _oval(s, left, top, w, h, color):
    o = s.shapes.add_shape(9, left, top, w, h)  # OVAL
    o.fill.solid(); o.fill.fore_color.rgb = color
    o.line.fill.background(); o.shadow.inherit = False
    return o


def _rect(s, left, top, w, h, color, rounded=False):
    o = s.shapes.add_shape(5 if rounded else 1, left, top, w, h)
    o.fill.solid(); o.fill.fore_color.rgb = color
    o.line.fill.background(); o.shadow.inherit = False
    return o


def _tricolor_strip(s, top=Inches(0), height=Inches(0.13)):
    """Fine bande tricolore (navy / teal / orange) en haut de la diapo."""
    w = SLIDE_W
    _rect(s, Inches(0), top, Emu(int(w * 0.55)), height, NAVY)
    _rect(s, Emu(int(w * 0.55)), top, Emu(int(w * 0.30)), height, TEAL)
    _rect(s, Emu(int(w * 0.85)), top, Emu(int(w * 0.15)), height, ORANGE)


def slide_titre(prs, periode):
    s = _blank_slide(prs)
    # Fond blanc
    bg = _rect(s, Inches(0), Inches(0), SLIDE_W, SLIDE_H, WHITE)

    # Formes décoratives aux couleurs de la charte (en grande partie hors-cadre)
    _oval(s, Inches(10.6), Inches(-2.0), Inches(5), Inches(5), TEAL)      # haut-droite
    _oval(s, Inches(-1.8), Inches(5.2), Inches(4), Inches(4), ORANGE)     # bas-gauche
    _oval(s, Inches(11.6), Inches(5.6), Inches(2.4), Inches(2.4), NAVY)   # bas-droite
    # Bande tricolore en haut
    _tricolor_strip(s)

    # Logo (fond blanc → pas besoin de carton)
    if os.path.exists(LOGO_PNG):
        try:
            s.shapes.add_picture(LOGO_PNG, Inches(5.46), Inches(1.5), height=Inches(2.0))
        except Exception:
            pass

    _add_textbox(s, Inches(1), Inches(3.9), Inches(11.3), Inches(1),
                 "Rapport de suivi des interventions", size=36, bold=True,
                 color=NAVY, align=PP_ALIGN.CENTER)
    _add_textbox(s, Inches(1), Inches(4.9), Inches(11.3), Inches(0.6),
                 periode, size=18, color=TEAL, align=PP_ALIGN.CENTER)

    # Petit accent tricolore sous le sous-titre
    cx = SLIDE_W / 2
    bw = Inches(0.7)
    _rect(s, Emu(int(cx - bw * 1.6)), Inches(5.55), bw, Inches(0.09), NAVY, rounded=True)
    _rect(s, Emu(int(cx - bw * 0.5)), Inches(5.55), bw, Inches(0.09), TEAL, rounded=True)
    _rect(s, Emu(int(cx + bw * 0.6)), Inches(5.55), bw, Inches(0.09), ORANGE, rounded=True)

    _add_textbox(s, Inches(1), Inches(6.7), Inches(11.3), Inches(0.5),
                 f"Généré le {datetime.now().strftime('%d/%m/%Y')}  ·  Aid'aux — Services d'aide à la personne",
                 size=11, color=GREY, align=PP_ALIGN.CENTER)
    return s


def _entete(s, titre, sous_titre=""):
    """En-tête sur fond blanc : bande tricolore + titre navy + accent latéral."""
    _tricolor_strip(s)
    # Petit bloc d'accent à gauche du titre
    _rect(s, Inches(0.6), Inches(0.42), Inches(0.14), Inches(0.62), TEAL, rounded=True)
    _add_textbox(s, Inches(0.95), Inches(0.32), Inches(11.5), Inches(0.6),
                 titre, size=26, bold=True, color=NAVY)
    if sous_titre:
        _add_textbox(s, Inches(0.97), Inches(0.88), Inches(11.5), Inches(0.4),
                     sous_titre, size=13, color=GREY)
    # Ligne de séparation fine sous l'en-tête
    _rect(s, Inches(0.6), Inches(1.32), Inches(12.13), Pt(1.2), RGBColor(0xE0,0xE3,0xEA))


def slide_synthese(prs, info, stats, evolution, periode, mois=None):
    s = _blank_slide(prs)
    _entete(s, "Synthèse globale", periode)

    total = stats["total"] or 1
    probs = stats["manquees"] + stats["partiels"] + stats["courtes"] + stats["longues"]

    # KPIs
    y = Inches(1.4)
    # Même périmètre que les autres cases (le mois choisi, sinon toute la période)
    _kpi_box(s, Inches(0.6), y, stats["total"], "Interventions" if mois else "Interventions totales", NAVY)
    _kpi_box(s, Inches(3.5), y, stats["manquees"],
             f"Manquées ({round(stats['manquees']/total*100,1)}%)", RED)
    _kpi_box(s, Inches(6.4), y, stats["partiels"],
             f"Badgeages partiels ({round(stats['partiels']/total*100,1)}%)", AMBER)
    _kpi_box(s, Inches(9.3), y, stats["courtes"] + stats["longues"],
             f"Durée incorrecte ({round((stats['courtes']+stats['longues'])/total*100,1)}%)", BLUE)

    # Graphiques
    if evolution:
        img = chart_evolution(evolution, mois_choisi=mois)
        s.shapes.add_picture(img, Inches(0.5), Inches(3.2), width=Inches(7.6))
    img2 = chart_repartition(stats, legend=True)
    s.shapes.add_picture(img2, Inches(8.4), Inches(3.2), width=Inches(4.4))

    _add_textbox(s, Inches(0.6), Inches(3.0), Inches(7), Inches(0.4),
                 "Évolution mensuelle", size=13, bold=True, color=NAVY)
    _add_textbox(s, Inches(8.5), Inches(3.0), Inches(4), Inches(0.4),
                 "Répartition par type", size=13, bold=True, color=NAVY)
    return s


def slide_classements(prs, stats_list, top_clients, periode):
    s = _blank_slide(prs)
    _entete(s, "Classements & alertes", periode)

    # Graphique top intervenants
    _add_textbox(s, Inches(0.6), Inches(1.3), Inches(7), Inches(0.4),
                 "Intervenants les plus en difficulté", size=14, bold=True, color=NAVY)
    _add_textbox(s, Inches(0.62), Inches(1.68), Inches(7), Inches(0.3),
                 "Parmi les intervenants ayant au moins 15 interventions sur la période",
                 size=10, color=GREY)
    img = chart_top_intervenants(stats_list, n=10)
    s.shapes.add_picture(img, Inches(0.5), Inches(2.1), width=Inches(7.4))

    # Tableau top clients
    _add_textbox(s, Inches(8.4), Inches(1.3), Inches(4.5), Inches(0.4),
                 "Bénéficiaires les plus impactés", size=14, bold=True, color=NAVY)
    rows = len(top_clients) + 1
    tbl = s.shapes.add_table(rows, 2, Inches(8.4), Inches(1.8),
                             Inches(4.4), Inches(0.4 * rows)).table
    tbl.cell(0, 0).text = "Bénéficiaire"
    tbl.cell(0, 1).text = "Problèmes"
    for j in range(2):
        c = tbl.cell(0, j)
        c.fill.solid(); c.fill.fore_color.rgb = NAVY
        c.text_frame.paragraphs[0].runs[0].font.color.rgb = WHITE
        c.text_frame.paragraphs[0].runs[0].font.bold = True
        c.text_frame.paragraphs[0].runs[0].font.size = Pt(11)
    for i, cl in enumerate(top_clients, start=1):
        tbl.cell(i, 0).text = cl["client"]
        tbl.cell(i, 1).text = str(cl["problemes"])
        for j in range(2):
            tbl.cell(i, j).text_frame.paragraphs[0].runs[0].font.size = Pt(10)
    return s


VERT  = RGBColor(0x1E, 0x7A, 0x45)
ROUGE = RGBColor(0xB3, 0x26, 0x1E)
ORANGE_TAUX = RGBColor(0xB3, 0x5C, 0x00)


def couleur_taux(t):
    """Mêmes seuils que l'appli : vert < 5 %, orange 5–10 %, rouge ≥ 10 %."""
    return ROUGE if t >= 10 else ORANGE_TAUX if t >= 5 else VERT


def _mois_avant(m):
    y, mo = map(int, m.split("-"))
    mo -= 1
    if mo == 0:
        y, mo = y - 1, 12
    return f"{y}-{mo:02d}"


def _num(v):
    return f"{v}".replace(".", ",")


def _ligne(s, left, top, width, morceaux, size=13):
    """Une ligne de texte composée de plusieurs morceaux (texte, gras, couleur)."""
    box = s.shapes.add_textbox(left, top, width, Inches(0.38))
    tf = box.text_frame; tf.word_wrap = True
    p = tf.paragraphs[0]
    for texte, gras, couleur in morceaux:
        r = p.add_run(); r.text = texte
        r.font.size = Pt(size); r.font.bold = gras; r.font.color.rgb = couleur; r.font.name = "Calibri"
    return box


def _tableau(s, left, top, width, entetes, lignes, largeurs):
    """Petit tableau : en-tête navy, lignes alternées bleu clair."""
    nb = len(lignes) + 1
    t = s.shapes.add_table(nb, len(entetes), left, top, width, Inches(0.27) * nb).table
    for j, w in enumerate(largeurs):
        t.columns[j].width = Inches(w)
    for i in range(nb):
        t.rows[i].height = Inches(0.27)
        for j in range(len(entetes)):
            c = t.cell(i, j)
            c.margin_left = c.margin_right = Inches(0.07)
            c.margin_top = c.margin_bottom = Inches(0.02)
            c.vertical_anchor = MSO_ANCHOR.MIDDLE
            texte = entetes[j] if i == 0 else str(lignes[i - 1][j])
            c.text = texte
            p = c.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.RIGHT if (j == len(entetes) - 1 and i > 0 and texte[:1].isdigit()) else PP_ALIGN.LEFT
            for r in p.runs:
                r.font.size = Pt(9.5 if i else 9); r.font.name = "Calibri"
                r.font.bold = (i == 0)
                r.font.color.rgb = WHITE if i == 0 else DARK
            c.fill.solid()
            c.fill.fore_color.rgb = NAVY if i == 0 else (RGBColor(0xEE, 0xF2, 0xF9) if i % 2 == 0 else WHITE)


def slide_intervenant(prs, nom, detail, moyenne_taux, mois=None):
    s = _blank_slide(prs)
    g = detail["global"]
    evo = detail["evolution"]
    periode = mois_label(mois) if mois else "toute la période"
    _entete(s, nom, f"Rapport individuel · {periode}")

    # ── Chiffres clés ──
    y = Inches(1.5)
    for i, (val, lib, col) in enumerate([
            (g["total"], "Interventions", NAVY),
            (g["problemes"], f"À problèmes ({_num(g['taux'])} %)", couleur_taux(g["taux"])),
            (g["manquees"], "Manquées", ROUGE if g["manquees"] else NAVY),
            (g["nb_clients"], "Bénéficiaires suivis", NAVY)]):
        _kpi_box(s, Inches(0.6 + i * 3.1), y, val, lib, col)

    # ── Comparaison à la moyenne + évolution vs mois précédent ──
    diff = round(g["taux"] - moyenne_taux, 1)
    if diff > 0:
        cmp = [("Au-dessus de la moyenne : ", False, DARK), (f"+{_num(diff)} pts", True, ROUGE)]
    elif diff < 0:
        cmp = [("En dessous de la moyenne : ", False, DARK), (f"−{_num(abs(diff))} pts", True, VERT)]
    else:
        cmp = [("Dans la moyenne", True, DARK)]
    cmp.append((f"  (taux moyen des intervenants : {_num(moyenne_taux)} %)", False, GREY))

    par_mois = {e["mois"]: e for e in evo}
    actuel = mois or (evo[-1]["mois"] if evo else None)
    precedent = _mois_avant(actuel) if actuel else None
    if actuel in par_mois and precedent in par_mois:
        t1, t0 = _taux_mois(par_mois[actuel]), _taux_mois(par_mois[precedent])
        e = round(t1 - t0, 1)
        cmp.append(("      Évolution ", False, DARK))
        cmp.append((f"{mois_label(actuel)} / {mois_label(precedent)} : ", False, GREY))
        if abs(e) < 0.5:
            cmp.append(("stable", True, DARK))
        elif e > 0:
            cmp.append((f"▲ +{_num(e)} pts (se dégrade)", True, ROUGE))
        else:
            cmp.append((f"▼ −{_num(abs(e))} pts (s'améliore)", True, VERT))
    _ligne(s, Inches(0.6), Inches(3.12), Inches(12.2), cmp, size=13)

    _ligne(s, Inches(0.6), Inches(3.52), Inches(12.2), [
        ("Détail : ", True, NAVY),
        (f"{g['manquees']} manquée(s)  ·  {g['partiels']} badgeage(s) partiel(s)  ·  "
         f"{g['courtes']} trop courte(s)  ·  {g['longues']} trop longue(s)", False, DARK)], size=12)

    # ── Graphique : 12 derniers mois jusqu'au mois choisi ──
    _add_textbox(s, Inches(0.6), Inches(4.0), Inches(7), Inches(0.3),
                 "Problèmes par mois", size=13, bold=True, color=NAVY)
    serie = [e for e in evo if not mois or e["mois"] <= mois][-12:]
    if serie:
        img = chart_intervenant_evolution(serie, mois_choisi=mois)
        pic = s.shapes.add_picture(img, Inches(0.45), Inches(4.3), height=Inches(3.05))
        if pic.width > Inches(7.4):  # garder la colonne de droite libre
            ratio = Inches(7.4) / pic.width
            pic.width = Inches(7.4); pic.height = int(pic.height * ratio)

    # ── Bénéficiaires les plus touchés ──
    x = Inches(8.1); w = 4.65
    _add_textbox(s, x, Inches(4.0), Inches(w), Inches(0.3),
                 "Bénéficiaires les plus touchés", size=13, bold=True, color=NAVY)
    clients = detail.get("top_clients") or []
    if clients:
        _tableau(s, x, Inches(4.33), Inches(w), ["Bénéficiaire", "Problèmes"],
                 [(c["client"][:38], c["problemes"]) for c in clients], [3.65, 1.0])
        y_ano = 4.33 + 0.27 * (len(clients) + 1) + 0.18
    else:
        _add_textbox(s, x, Inches(4.33), Inches(w), Inches(0.3), "Aucun problème sur la période.", size=11, color=GREY)
        y_ano = 4.8

    # ── Dernières anomalies ──
    dernieres = detail.get("dernieres") or []
    if dernieres and y_ano < 6.4:
        _add_textbox(s, x, Inches(y_ano), Inches(w), Inches(0.3),
                     "Dernières anomalies", size=13, bold=True, color=NAVY)
        place = int((7.35 - (y_ano + 0.33)) / 0.27) - 1
        lignes = []
        for d in dernieres[:max(place, 1)]:
            dp = (d.get("date_prevue") or "")
            date = f"{dp[8:10]}/{dp[5:7]}" if len(dp) >= 10 else ""
            ecart = d.get("diff_minutes")
            ecart = f"{'+' if ecart > 0 else '−'}{abs(round(ecart))} min" if isinstance(ecart, (int, float)) else ""
            lignes.append((date, (d.get("client") or "")[:24], d.get("type_probleme") or "", ecart))
        _tableau(s, x, Inches(y_ano + 0.33), Inches(w), ["Date", "Bénéficiaire", "Type", "Écart"],
                 lignes, [0.6, 1.95, 1.35, 0.75])
    return s


def slide_mensuel(prs, mois_data):
    s = _blank_slide(prs)
    _entete(s, mois_label(mois_data["mois"]), "Bilan mensuel")

    total = mois_data["total"] or 1
    y = Inches(1.4)
    _kpi_box(s, Inches(0.6), y, mois_data["total"], "Interventions", NAVY)
    _kpi_box(s, Inches(3.5), y, mois_data["problemes"],
             f"À problèmes ({mois_data['taux']}%)", AMBER)
    _kpi_box(s, Inches(6.4), y, mois_data["manquees"], "Manquées", RED)
    _kpi_box(s, Inches(9.3), y, mois_data["courtes"] + mois_data["longues"],
             "Durée incorrecte", BLUE)

    # Variation vs mois précédent
    if mois_data.get("variation") is not None:
        v = mois_data["variation"]
        if v > 0:
            txt, col = f"▲ Taux de problèmes en hausse de {v} pts vs mois précédent", RED
        elif v < 0:
            txt, col = f"▼ Taux de problèmes en baisse de {abs(v)} pts vs mois précédent", RGBColor(0x1E,0x88,0x49)
        else:
            txt, col = "= Taux de problèmes stable vs mois précédent", GREY
    else:
        txt, col = "Premier mois de la période — pas de comparaison disponible", GREY
    _add_textbox(s, Inches(0.6), Inches(3.2), Inches(12), Inches(0.5),
                 txt, size=15, bold=True, color=col)

    # Détail par type (colonne gauche)
    _add_textbox(s, Inches(0.6), Inches(4.1), Inches(5), Inches(0.4),
                 "Détail par type de problème", size=14, bold=True, color=NAVY)
    details = [
        ("Manquées", mois_data["manquees"], C_MANQ),
        ("Badgeages partiels", mois_data["partiels"], C_PART),
        ("Trop courtes", mois_data["courtes"], C_COURT),
        ("Trop longues", mois_data["longues"], C_LONG),
        ("Non renseigné", mois_data.get("na", 0), C_NA),
    ]
    yy = 4.7
    for label, val, hexcol in details:
        rgb = RGBColor(int(hexcol[1:3],16), int(hexcol[3:5],16), int(hexcol[5:7],16))
        dot = s.shapes.add_shape(9, Inches(0.7), Inches(yy+0.05), Inches(0.18), Inches(0.18))
        dot.fill.solid(); dot.fill.fore_color.rgb = rgb; dot.line.fill.background(); dot.shadow.inherit=False
        _add_textbox(s, Inches(1.0), Inches(yy-0.08), Inches(3), Inches(0.4),
                     f"{label} : {val}", size=13, color=DARK)
        yy += 0.5

    # Camembert (droite)
    img = chart_repartition({
        "total": mois_data["total"], "na": mois_data.get("na", 0),
        "manquees": mois_data["manquees"], "partiels": mois_data["partiels"],
        "courtes": mois_data["courtes"], "longues": mois_data["longues"],
    }, legend=True)
    s.shapes.add_picture(img, Inches(7.4), Inches(3.9), width=Inches(5.0))
    return s


# ─────────────────────────────────────────────────────────
# Assemblage
# ─────────────────────────────────────────────────────────

def collecter_donnees(sections, mois=None, intervenants=None):
    """Rassemble toutes les données du rapport (communes au PowerPoint et au PDF)."""
    info = db.get_global_info()
    periode = ""
    if info["period_min"] and info["period_max"]:
        def fr(iso):
            d = iso.split(" ")[0].split("-")
            return f"{d[2]}/{d[1]}/{d[0]}"
        periode = f"Période : {fr(info['period_min'])} – {fr(info['period_max'])}"
    if mois:
        periode = f"Mois : {mois_label(mois)}"

    d = {"sections": sections, "mois": mois, "info": info, "periode": periode,
         "stats": db.get_stats(mois=mois), "evolution": db.get_monthly_evolution()}

    if "classements" in sections or "intervenants" in sections:
        d["stats_list"] = db.stats_par_intervenant(mois=mois)
    if "classements" in sections:
        d["top_clients"] = db.top_clients_problemes(mois=mois, limit=10)
    if "intervenants" in sections:
        stats_list = d["stats_list"]
        d["moyenne"] = round(sum(x["taux"] for x in stats_list) / len(stats_list), 1) if stats_list else 0
        if intervenants:
            # Sélection précise : on inclut même sans problème
            voulus = set(intervenants)
            choisis = [x for x in stats_list if x["intervenant"] in voulus]
        else:
            # Tous ceux ayant au moins un problème (triés par gravité)
            choisis = [x for x in stats_list if x["problemes"] > 0]
        details = db.details_intervenants([x["intervenant"] for x in choisis], mois=mois)
        d["fiches"] = [(x["intervenant"], details[x["intervenant"]]) for x in choisis]
    if "mensuel" in sections:
        d["mensuel"] = db.stats_mensuelles_detaillees()
    return d


def generer_rapport(sections, mois=None, intervenants=None, format="pptx"):
    """
    sections : liste parmi ['synthese','classements','intervenants','mensuel']
    mois : filtre optionnel (YYYY-MM)
    intervenants : liste optionnelle de noms. Si fournie, les fiches ne concernent
                   que ces intervenants (même sans problème). Sinon, tous ceux
                   ayant au moins un problème.
    format : "pptx" (PowerPoint) ou "pdf".
    Retourne un BytesIO.
    """
    d = collecter_donnees(sections, mois=mois, intervenants=intervenants)
    if format == "pdf":
        import rapport_pdf
        return rapport_pdf.generer_pdf(d)

    prs = Presentation()
    prs.slide_width = SLIDE_W
    prs.slide_height = SLIDE_H

    slide_titre(prs, d["periode"])
    if "synthese" in sections:
        slide_synthese(prs, d["info"], d["stats"], d["evolution"], d["periode"], mois=mois)
    if "classements" in sections:
        slide_classements(prs, d["stats_list"], d["top_clients"], d["periode"])
    if "intervenants" in sections:
        for nom, detail in d["fiches"]:
            slide_intervenant(prs, nom, detail, d["moyenne"], mois=mois)
    if "mensuel" in sections:
        for md in d["mensuel"]:
            slide_mensuel(prs, md)

    buf = io.BytesIO()
    prs.save(buf)
    buf.seek(0)
    return buf
