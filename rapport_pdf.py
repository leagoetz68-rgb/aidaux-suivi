# rapport_pdf.py — Version PDF (A4 paysage) du rapport de suivi.
# Même contenu que le PowerPoint (reports.py) : mêmes données, mêmes graphiques.
# Les pages sont dessinées dans un repère de 13,33 x 7,5 pouces (celui des diapos),
# puis réduites pour tenir sur une page A4 paysage imprimable.

import io
import os
from datetime import datetime

import matplotlib
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

import reports as R

# Police DejaVu (livrée avec matplotlib) : accents et flèches ▲▼ bien affichés
_FONTS = os.path.join(matplotlib.get_data_path(), "fonts", "ttf")
pdfmetrics.registerFont(TTFont("Txt", os.path.join(_FONTS, "DejaVuSans.ttf")))
pdfmetrics.registerFont(TTFont("TxtB", os.path.join(_FONTS, "DejaVuSans-Bold.ttf")))

PAGE_W, PAGE_H = landscape(A4)
VW, VH = 13.333, 7.5                       # repère « diapo » en pouces
ECHELLE = PAGE_W / (VW * 72)               # réduction pour tenir en A4
DY = (PAGE_H - VH * 72 * ECHELLE) / 2 / ECHELLE   # centrage vertical

NAVY, TEAL, ORANGE = "#000F9F", "#00BBB4", "#FF4713"
DARK, GREY, LIGNE = "#1A1A1A", "#6B7280", "#E0E3EA"
ROUGE, VERT, ORANGE_TAUX = "#B3261E", "#1E7A45", "#B35C00"
ZEBRE = "#EEF2F9"


def _couleur_taux(t):
    return ROUGE if t >= 10 else ORANGE_TAUX if t >= 5 else VERT


class Page:
    """Petite surcouche : coordonnées en pouces depuis le haut à gauche."""

    def __init__(self, c):
        self.c = c

    def _y(self, y, h=0):
        return (VH - y - h) * 72 + DY

    def rect(self, x, y, w, h, couleur, trait=None, arrondi=0):
        c = self.c
        c.setFillColor(couleur)
        if trait:
            c.setStrokeColor(trait); c.setLineWidth(0.75)
        c.roundRect(x * 72, self._y(y, h), w * 72, h * 72, arrondi * 72,
                    stroke=1 if trait else 0, fill=1)

    def texte(self, x, y, txt, taille=12, gras=False, couleur=DARK, align="left", largeur=None):
        """Écrit du texte (y = haut de la ligne). Retourne le y sous le texte."""
        c = self.c
        police = "TxtB" if gras else "Txt"
        lignes = simpleSplit(str(txt), police, taille, largeur * 72) if largeur else [str(txt)]
        c.setFillColor(couleur); c.setFont(police, taille)
        for i, l in enumerate(lignes):
            yy = self._y(y) - taille * 0.95 - i * taille * 1.25
            if align == "center":
                c.drawCentredString(x * 72, yy, l)
            elif align == "right":
                c.drawRightString(x * 72, yy, l)
            else:
                c.drawString(x * 72, yy, l)
        return y + len(lignes) * taille * 1.25 / 72

    def morceaux(self, x, y, parts, taille=12):
        """Une ligne composée de morceaux (texte, gras, couleur)."""
        c = self.c
        xx = x * 72
        for txt, gras, couleur in parts:
            police = "TxtB" if gras else "Txt"
            c.setFont(police, taille); c.setFillColor(couleur)
            c.drawString(xx, self._y(y) - taille * 0.95, txt)
            xx += pdfmetrics.stringWidth(txt, police, taille)

    def image(self, flux, x, y, largeur=None, hauteur=None):
        img = ImageReader(flux)
        iw, ih = img.getSize()
        if largeur and hauteur:
            r = min(largeur / iw, hauteur / ih)
        elif largeur:
            r = largeur / iw
        else:
            r = hauteur / ih
        w, h = iw * r, ih * r
        self.c.drawImage(img, x * 72, self._y(y, h), w * 72, h * 72, mask="auto")
        return y + h

    def kpi(self, x, y, valeur, libelle, couleur, w=2.7, h=1.35):
        self.rect(x, y, w, h, "#FFFFFF", trait="#E5E7EB", arrondi=0.08)
        self.texte(x + w / 2, y + 0.25, valeur, 30, True, couleur, "center")
        self.texte(x + w / 2, y + 0.9, libelle, 10.5, False, GREY, "center")

    def tableau(self, x, y, entetes, lignes, largeurs, h=0.27, taille=9.5):
        for i, ligne in enumerate([entetes] + lignes):
            fond = NAVY if i == 0 else (ZEBRE if i % 2 == 0 else "#FFFFFF")
            self.rect(x, y + i * h, sum(largeurs), h, fond)
            xx = x
            for j, (val, w) in enumerate(zip(ligne, largeurs)):
                val = str(val)
                droite = i > 0 and j == len(largeurs) - 1 and val[:1].isdigit()
                coul = "#FFFFFF" if i == 0 else DARK
                t = taille - 0.5 if i == 0 else taille
                ty = y + i * h + (h - t * 1.2 / 72) / 2
                if droite:
                    self.texte(xx + w - 0.07, ty, val, t, i == 0, coul, "right")
                else:
                    self.texte(xx + 0.07, ty, val, t, i == 0, coul)
                xx += w
        return y + h * (len(lignes) + 1)

    def bande_tricolore(self):
        self.rect(0, 0, VW * 0.55, 0.13, NAVY)
        self.rect(VW * 0.55, 0, VW * 0.30, 0.13, TEAL)
        self.rect(VW * 0.85, 0, VW * 0.15, 0.13, ORANGE)

    def entete(self, titre, sous_titre=""):
        self.bande_tricolore()
        self.rect(0.6, 0.42, 0.14, 0.62, TEAL, arrondi=0.05)
        self.texte(0.95, 0.36, titre, 24, True, NAVY)
        if sous_titre:
            self.texte(0.97, 0.9, sous_titre, 12, False, GREY)
        self.rect(0.6, 1.32, 12.13, 0.017, LIGNE)


def _nouvelle_page(c, premiere=False):
    if not premiere:
        c.showPage()
    c.scale(ECHELLE, ECHELLE)
    return Page(c)


# ───────────────────────── Pages ─────────────────────────

def page_titre(p, periode):
    p.bande_tricolore()
    if os.path.exists(R.LOGO_PNG):
        try:
            p.image(R.LOGO_PNG, VW / 2 - 1.0, 1.4, hauteur=2.0)
        except Exception:
            pass
    p.texte(VW / 2, 3.9, "Rapport de suivi des interventions", 32, True, NAVY, "center")
    p.texte(VW / 2, 4.85, periode, 16, False, TEAL, "center")
    for i, coul in enumerate([NAVY, TEAL, ORANGE]):
        p.rect(VW / 2 - 1.12 + i * 0.77, 5.5, 0.7, 0.09, coul, arrondi=0.04)
    p.texte(VW / 2, 6.7, f"Généré le {datetime.now().strftime('%d/%m/%Y')}  ·  Aid'aux — Services d'aide à la personne",
            10, False, GREY, "center")


def page_synthese(p, info, stats, evolution, periode, mois=None):
    p.entete("Synthèse globale", periode)
    total = stats["total"] or 1
    pct = lambda v: R._num(round(v / total * 100, 1))
    # Même périmètre que les autres cases (le mois choisi, sinon toute la période)
    p.kpi(0.6, 1.5, stats["total"], "Interventions" if mois else "Interventions totales", NAVY)
    p.kpi(3.7, 1.5, stats["manquees"], f"Manquées ({pct(stats['manquees'])} %)", ROUGE)
    p.kpi(6.8, 1.5, stats["partiels"], f"Badgeages partiels ({pct(stats['partiels'])} %)", ORANGE_TAUX)
    p.kpi(9.9, 1.5, stats["courtes"] + stats["longues"],
          f"Durée incorrecte ({pct(stats['courtes'] + stats['longues'])} %)", NAVY)
    p.texte(0.6, 3.1, "Évolution mensuelle", 13, True, NAVY)
    p.texte(8.5, 3.1, "Répartition par type", 13, True, NAVY)
    if evolution:
        p.image(R.chart_evolution(evolution, mois_choisi=mois), 0.5, 3.45, largeur=7.6, hauteur=3.8)
    p.image(R.chart_repartition(stats, legend=True), 8.6, 3.45, largeur=4.0, hauteur=3.8)


def page_classements(p, stats_list, top_clients, periode):
    p.entete("Classements & alertes", periode)
    p.texte(0.6, 1.5, "Intervenants les plus en difficulté", 13, True, NAVY)
    p.texte(0.62, 1.85, "Parmi les intervenants ayant au moins 15 interventions sur la période", 9.5, False, GREY)
    p.image(R.chart_top_intervenants(stats_list, n=10), 0.5, 2.2, largeur=7.4, hauteur=5.0)
    p.texte(8.4, 1.5, "Bénéficiaires les plus impactés", 13, True, NAVY)
    p.tableau(8.4, 1.95, ["Bénéficiaire", "Problèmes"],
              [(c["client"][:40], c["problemes"]) for c in top_clients], [3.4, 1.0], h=0.36, taille=10)


def page_intervenant(p, nom, detail, moyenne, mois=None):
    g, evo = detail["global"], detail["evolution"]
    p.entete(nom, f"Rapport individuel · {R.mois_label(mois) if mois else 'toute la période'}")

    for i, (val, lib, col) in enumerate([
            (g["total"], "Interventions", NAVY),
            (g["problemes"], f"À problèmes ({R._num(g['taux'])} %)", _couleur_taux(g["taux"])),
            (g["manquees"], "Manquées", ROUGE if g["manquees"] else NAVY),
            (g["nb_clients"], "Bénéficiaires suivis", NAVY)]):
        p.kpi(0.6 + i * 3.1, 1.5, val, lib, col, h=1.3)

    diff = round(g["taux"] - moyenne, 1)
    if diff > 0:
        parts = [("Au-dessus de la moyenne : ", False, DARK), (f"+{R._num(diff)} pts", True, ROUGE)]
    elif diff < 0:
        parts = [("En dessous de la moyenne : ", False, DARK), (f"−{R._num(abs(diff))} pts", True, VERT)]
    else:
        parts = [("Dans la moyenne", True, DARK)]
    parts.append((f"  (taux moyen : {R._num(moyenne)} %)", False, GREY))
    par_mois = {e["mois"]: e for e in evo}
    actuel = mois or (evo[-1]["mois"] if evo else None)
    precedent = R._mois_avant(actuel) if actuel else None
    if actuel in par_mois and precedent in par_mois:
        e = round(R._taux_mois(par_mois[actuel]) - R._taux_mois(par_mois[precedent]), 1)
        parts += [("     Évolution ", False, DARK), (f"{R.mois_label(actuel)} / {R.mois_label(precedent)} : ", False, GREY)]
        if abs(e) < 0.5:
            parts.append(("stable", True, DARK))
        elif e > 0:
            parts.append((f"▲ +{R._num(e)} pts (se dégrade)", True, ROUGE))
        else:
            parts.append((f"▼ −{R._num(abs(e))} pts (s'améliore)", True, VERT))
    p.morceaux(0.6, 3.05, parts, 12)
    p.morceaux(0.6, 3.45, [("Détail : ", True, NAVY),
                          (f"{g['manquees']} manquée(s)  ·  {g['partiels']} badgeage(s) partiel(s)  ·  "
                           f"{g['courtes']} trop courte(s)  ·  {g['longues']} trop longue(s)", False, DARK)], 11)

    p.texte(0.6, 3.95, "Problèmes par mois", 13, True, NAVY)
    serie = [e for e in evo if not mois or e["mois"] <= mois][-12:]
    if serie:
        p.image(R.chart_intervenant_evolution(serie, mois_choisi=mois), 0.45, 4.3, largeur=7.4, hauteur=3.05)

    x, w = 8.1, 4.65
    p.texte(x, 3.95, "Bénéficiaires les plus touchés", 13, True, NAVY)
    clients = detail.get("top_clients") or []
    if clients:
        y = p.tableau(x, 4.3, ["Bénéficiaire", "Problèmes"],
                      [(c["client"][:38], c["problemes"]) for c in clients], [3.65, 1.0])
    else:
        p.texte(x, 4.3, "Aucun problème sur la période.", 10.5, False, GREY)
        y = 4.7
    dernieres = detail.get("dernieres") or []
    y += 0.2
    if dernieres and y < 6.4:
        p.texte(x, y, "Dernières anomalies", 13, True, NAVY)
        place = max(int((7.8 - (y + 0.33)) / 0.27) - 1, 1)
        lignes = []
        for d in dernieres[:place]:
            dp = d.get("date_prevue") or ""
            date = f"{dp[8:10]}/{dp[5:7]}" if len(dp) >= 10 else ""
            ec = d.get("diff_minutes")
            ec = f"{'+' if ec > 0 else '−'}{abs(round(ec))} min" if isinstance(ec, (int, float)) else ""
            lignes.append((date, (d.get("client") or "")[:22], d.get("type_probleme") or "", ec))
        p.tableau(x, y + 0.33, ["Date", "Bénéficiaire", "Type", "Écart"], lignes, [0.6, 1.95, 1.35, 0.75])


def page_mensuel(p, md):
    p.entete(R.mois_label(md["mois"]), "Bilan mensuel")
    p.kpi(0.6, 1.5, md["total"], "Interventions", NAVY)
    p.kpi(3.7, 1.5, md["problemes"], f"À problèmes ({R._num(md['taux'])} %)", _couleur_taux(md["taux"]))
    p.kpi(6.8, 1.5, md["manquees"], "Manquées", ROUGE)
    p.kpi(9.9, 1.5, md["courtes"] + md["longues"], "Durée incorrecte", NAVY)
    v = md.get("variation")
    if v is None:
        txt, col = "Premier mois de la période — pas de comparaison disponible", GREY
    elif v > 0:
        txt, col = f"▲ Taux de problèmes en hausse de {R._num(v)} pts par rapport au mois précédent", ROUGE
    elif v < 0:
        txt, col = f"▼ Taux de problèmes en baisse de {R._num(abs(v))} pts par rapport au mois précédent", VERT
    else:
        txt, col = "= Taux de problèmes stable par rapport au mois précédent", GREY
    p.texte(0.6, 3.2, txt, 14, True, col)
    p.texte(0.6, 4.1, "Détail par type de problème", 13, True, NAVY)
    yy = 4.65
    for lib, val, coul in [("Manquées", md["manquees"], R.C_MANQ), ("Badgeages partiels", md["partiels"], R.C_PART),
                           ("Trop courtes", md["courtes"], R.C_COURT), ("Trop longues", md["longues"], R.C_LONG),
                           ("Non renseigné", md.get("na", 0), R.C_NA)]:
        p.rect(0.7, yy + 0.04, 0.18, 0.18, coul, arrondi=0.09)
        p.texte(1.0, yy, f"{lib} : {val}", 12)
        yy += 0.48
    p.image(R.chart_repartition({k: md.get(k, 0) for k in ("total", "na", "manquees", "partiels", "courtes", "longues")}, legend=True),
            7.6, 3.85, largeur=4.6, hauteur=3.7)


def generer_pdf(d):
    """d : données préparées par reports.collecter_donnees()."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(PAGE_W, PAGE_H))
    c.setTitle("Rapport de suivi des interventions — Aid'aux")
    c.setAuthor("Aid'aux suivi")
    sections = d["sections"]

    page_titre(_nouvelle_page(c, premiere=True), d["periode"])
    if "synthese" in sections:
        page_synthese(_nouvelle_page(c), d["info"], d["stats"], d["evolution"], d["periode"], mois=d["mois"])
    if "classements" in sections:
        page_classements(_nouvelle_page(c), d["stats_list"], d["top_clients"], d["periode"])
    if "intervenants" in sections:
        for nom, detail in d["fiches"]:
            page_intervenant(_nouvelle_page(c), nom, detail, d["moyenne"], mois=d["mois"])
    if "mensuel" in sections:
        for md in d["mensuel"]:
            page_mensuel(_nouvelle_page(c), md)
    c.save()
    buf.seek(0)
    return buf
