"""
absences.py - Absences des intervenants.

Deux sources :
1. Ximi (route api/agentAbsences) : vraies absences avec leur motif (absence,
   maladie...). En novembre 2026 cette route renvoie « 401 Invalid principal » :
   la clé API n'a pas encore le droit de la lire. Dès que Xelya ouvre l'accès,
   la synchronisation se met à fonctionner toute seule.
   Les noms exacts des champs renvoyés par Ximi ne sont pas encore connus : la
   lecture essaie plusieurs noms courants (voir _premier()). Chaque absence brute
   est aussi gardée en JSON (colonne brut) pour pouvoir ajuster si besoin.
2. Absences probables : journées où l'intervenant avait au moins
   MIN_INTERVENTIONS_JOUR interventions prévues et où toutes sont « Manquées ».
3. Import CSV : export des absences fait depuis Ximi, déposé sur la page
   Absences (voir importer_csv()). Ces lignes sont rangées dans la même table
   avec source = 'csv' et comptent comme de vraies absences.
"""
import csv
import hashlib
import io
import json
import re
import unicodedata
import time
from collections import defaultdict
from datetime import date, datetime, timedelta

import database as db
import ximi

ROUTE_XIMI = "api/agentAbsences"
MIN_INTERVENTIONS_JOUR = 2
INTERVALLE_SYNCHRO_HEURES = 6
SANS_MOTIF = "Non précisé"

CHAMPS_AGENT = ["Agent", "Employee", "Intervenant"]
CHAMPS_AGENT_ID = ["AgentId", "EmployeeId", "IntervenantId"]
CHAMPS_DEBUT = ["Start", "StartDate", "BeginDate", "Begin", "From", "DateFrom", "DateStart", "StartTime"]
CHAMPS_FIN = ["End", "EndDate", "Finish", "To", "DateTo", "DateEnd", "EndTime"]
CHAMPS_MOTIF = ["Reason", "AbsenceReason", "AbsenceType", "Type", "Motive", "Motif",
                "Category", "Nature", "Kind", "Label", "Comments", "Comment"]


# ─────────────────────────────────────────────────────────
# Table
# ─────────────────────────────────────────────────────────

def init_table():
    conn = db.get_conn()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS absences_ximi (
            id          TEXT PRIMARY KEY,
            agent_id    TEXT,
            intervenant TEXT,
            debut       TEXT,
            fin         TEXT,
            motif       TEXT,
            brut        TEXT,
            vu_le       TEXT
        )
    """)
    conn.execute("ALTER TABLE absences_ximi ADD COLUMN IF NOT EXISTS source TEXT DEFAULT 'ximi'")
    conn.commit()
    conn.close()


# ─────────────────────────────────────────────────────────
# Lecture des champs Ximi (noms encore inconnus)
# ─────────────────────────────────────────────────────────

def _premier(item, cles):
    for k in cles:
        v = item.get(k)
        if v not in (None, "", [], {}):
            return v
    return None


def _libelle(v):
    """Un motif peut être un texte, un nombre ou un objet {Label: ...}."""
    if v is None:
        return None
    if isinstance(v, dict):
        return _premier(v, ["Label", "DisplayName", "Name", "Libelle", "Code", "Value"])
    return str(v).strip() or None


def _dt(v):
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v)[:19])
    except ValueError:
        return None


_cache_noms = {}


def _nom_agent(item):
    agent = _premier(item, CHAMPS_AGENT)
    agent_id = None
    if isinstance(agent, dict):
        agent_id = agent.get("Id")
        nom = agent.get("DisplayName")
        if not nom and (agent.get("LastName") or agent.get("FirstName")):
            nom = f"{agent.get('LastName') or ''}, {agent.get('FirstName') or ''}".strip(", ")
        if nom:
            return agent_id, nom.strip()
    elif isinstance(agent, str):
        return None, agent.strip()

    agent_id = agent_id or _premier(item, CHAMPS_AGENT_ID)
    if not agent_id:
        return None, ""
    if agent_id not in _cache_noms:
        try:
            a = ximi.get(f"api/agents/{agent_id}", timeout=8)
            _cache_noms[agent_id] = (a.get("DisplayName")
                                     or f"{a.get('LastName') or ''}, {a.get('FirstName') or ''}".strip(", "))
        except Exception:
            _cache_noms[agent_id] = f"Intervenant n°{agent_id}"
    return agent_id, _cache_noms[agent_id]


# ─────────────────────────────────────────────────────────
# Synchronisation depuis Ximi
# ─────────────────────────────────────────────────────────

def maintenant():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def synchro_necessaire():
    derniere = db.get_meta("absences_derniere_synchro")
    if not derniere:
        return True
    try:
        return datetime.now() - datetime.fromisoformat(derniere) > timedelta(hours=INTERVALLE_SYNCHRO_HEURES)
    except ValueError:
        return True


def synchroniser(budget_secondes=20):
    """Lit les absences Ximi page par page (reprend là où on s'était arrêté)."""
    t0 = time.time()
    vu_le = maintenant()
    offset = int(db.get_meta("absences_offset") or 0)
    if offset == 0:
        db.set_meta("absences_debut_tour", vu_le)

    conn = db.get_conn()
    lues, tour_termine = 0, False
    try:
        while time.time() - t0 < budget_secondes:
            res = ximi.get(ROUTE_XIMI, {"Top": 500, "Offset": offset}, timeout=15)
            items = res.get("Results", res if isinstance(res, list) else [])
            for it in items:
                debut = _dt(_premier(it, CHAMPS_DEBUT))
                if not debut:
                    continue
                fin = _dt(_premier(it, CHAMPS_FIN)) or debut
                agent_id, nom = _nom_agent(it)
                motif = _libelle(_premier(it, CHAMPS_MOTIF)) or SANS_MOTIF
                ident = str(it.get("Id") or f"{agent_id}-{debut.isoformat()}")
                conn.execute("""
                    INSERT INTO absences_ximi (id, agent_id, intervenant, debut, fin, motif, brut, vu_le)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (id) DO UPDATE SET
                        agent_id = excluded.agent_id, intervenant = excluded.intervenant,
                        debut = excluded.debut, fin = excluded.fin, motif = excluded.motif,
                        brut = excluded.brut, vu_le = excluded.vu_le
                """, (ident, str(agent_id or ""), nom, debut.strftime("%Y-%m-%d %H:%M"),
                      fin.strftime("%Y-%m-%d %H:%M"), motif,
                      json.dumps(it, ensure_ascii=False)[:4000], vu_le))
            lues += len(items)
            offset += len(items)
            if not (isinstance(res, dict) and res.get("HasMoreRows")) or not items:
                tour_termine = True
                break
        if tour_termine:
            debut_tour = db.get_meta("absences_debut_tour") or vu_le
            conn.execute("DELETE FROM absences_ximi WHERE COALESCE(source, 'ximi') = 'ximi' AND vu_le < ?",
                         (debut_tour,))
        conn.commit()
    except Exception as e:
        conn.close()
        message = str(e)
        acces_refuse = message.startswith("401") or message.startswith("403")
        db.set_meta("absences_acces", "refuse" if acces_refuse else "erreur")
        db.set_meta("absences_erreur", message[:300])
        db.set_meta("absences_derniere_synchro", datetime.now().isoformat(timespec="seconds"))
        return {"ok": False, "acces_refuse": acces_refuse, "erreur": message[:300]}
    conn.close()

    db.set_meta("absences_offset", "0" if tour_termine else str(offset))
    db.set_meta("absences_acces", "ok")
    db.set_meta("absences_erreur", "")
    db.set_meta("absences_derniere_synchro", datetime.now().isoformat(timespec="seconds"))
    return {"ok": True, "lues": lues, "tour_termine": tour_termine}


# ─────────────────────────────────────────────────────────
# Calcul des statistiques
# ─────────────────────────────────────────────────────────

def _jours(debut, fin):
    """Liste des jours (date) couverts par une absence, bornes incluses."""
    d, f = debut.date(), fin.date()
    if f < d:
        f = d
    n = min((f - d).days, 366)
    return [d + timedelta(days=i) for i in range(n + 1)]


def _absences_ximi():
    conn = db.get_conn()
    rows = conn.execute(
        "SELECT intervenant, debut, fin, motif, source FROM absences_ximi ORDER BY debut DESC"
    ).fetchall()
    conn.close()
    res = []
    for r in rows:
        debut, fin = _dt(r["debut"]), _dt(r["fin"])
        if debut:
            res.append({"intervenant": r["intervenant"], "debut": debut,
                        "fin": max(fin or debut, debut), "motif": _joli_motif(r["motif"] or "") or SANS_MOTIF})
    return _regrouper(res)


def _regrouper(absences):
    """Fusionne les absences d'un même intervenant et même motif qui se suivent
    ou se chevauchent (ex. un PDF donne une ligne par jour)."""
    absences.sort(key=lambda a: (a["intervenant"], a["motif"], a["debut"]))
    res = []
    for a in absences:
        p = res[-1] if res else None
        if (p and p["intervenant"] == a["intervenant"] and p["motif"] == a["motif"]
                and a["debut"].date() <= p["fin"].date() + timedelta(days=1)):
            p["fin"] = max(p["fin"], a["fin"])
        else:
            res.append(dict(a))
    res.sort(key=lambda a: a["debut"], reverse=True)
    return res


def _absences_probables():
    """Journées où toutes les interventions prévues (au moins N) sont Manquées."""
    exclus = db.get_intervenants_exclus()
    conn = db.get_conn()
    rows = conn.execute("""
        SELECT intervenant, SUBSTR(date_prevue, 1, 10) AS jour,
               COUNT(*) AS prevues,
               SUM(CASE WHEN timing = 'Manquée' THEN 1 ELSE 0 END) AS manquees
        FROM interventions
        WHERE intervenant IS NOT NULL AND intervenant <> ''
        GROUP BY intervenant, SUBSTR(date_prevue, 1, 10)
        HAVING COUNT(*) >= ?
           AND SUM(CASE WHEN timing = 'Manquée' THEN 1 ELSE 0 END) = COUNT(*)
        ORDER BY jour DESC
    """, (MIN_INTERVENTIONS_JOUR,)).fetchall()
    conn.close()
    res = []
    for r in rows:
        if r["intervenant"] in exclus:
            continue
        d = _dt(r["jour"] + "T00:00:00")
        if d:
            res.append({"intervenant": r["intervenant"], "debut": d, "fin": d,
                        "motif": "Probable", "prevues": int(r["prevues"])})
    return res


def _mois_continus(mois_presents, mois_filtre=None):
    """Tous les mois entre le premier et le dernier, même sans absence."""
    if mois_filtre:
        return [mois_filtre]
    if not mois_presents:
        return []
    a, b = min(mois_presents), max(mois_presents)
    y, m = int(a[:4]), int(a[5:7])
    res = []
    while f"{y:04d}-{m:02d}" <= b:
        res.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return res


def _agreger(absences, mois=None, intervenant=None):
    par_mois = defaultdict(lambda: defaultdict(int))        # mois -> motif -> jours
    par_interv = defaultdict(lambda: defaultdict(int))      # intervenant -> motif -> jours
    motifs = defaultdict(int)
    liste = []
    for a in absences:
        if intervenant and a["intervenant"] != intervenant:
            continue
        jours = [j for j in _jours(a["debut"], a["fin"])
                 if not mois or j.strftime("%Y-%m") == mois]
        if not jours:
            continue
        for j in jours:
            par_mois[j.strftime("%Y-%m")][a["motif"]] += 1
        par_interv[a["intervenant"]][a["motif"]] += len(jours)
        motifs[a["motif"]] += len(jours)
        ligne = {
            "intervenant": a["intervenant"],
            "debut": a["debut"].strftime("%d/%m/%Y"),
            "fin": a["fin"].strftime("%d/%m/%Y"),
            "jours": len(jours),
            "motif": a["motif"],
        }
        if "prevues" in a:
            ligne["prevues"] = a["prevues"]
        liste.append(ligne)

    return {
        "motifs": sorted(motifs, key=lambda m: -motifs[m]),
        "total_jours": sum(motifs.values()),
        "par_motif": dict(motifs),
        "par_mois": [{"mois": m, "jours": sum(par_mois[m].values()) if m in par_mois else 0,
                      "par_motif": dict(par_mois[m]) if m in par_mois else {}}
                     for m in _mois_continus(par_mois.keys(), mois)],
        "par_intervenant": sorted(
            [{"intervenant": i, "jours": sum(v.values()), "par_motif": dict(v)}
             for i, v in par_interv.items()],
            key=lambda x: -x["jours"]),
        "liste": liste,
    }


def statistiques(mois=None, intervenant=None):
    ximi_abs = _absences_ximi()
    probables = _absences_probables()
    tous_mois = sorted({j.strftime("%Y-%m") for a in ximi_abs + probables
                        for j in _jours(a["debut"], a["fin"])}, reverse=True)
    tous_interv = sorted({a["intervenant"] for a in ximi_abs + probables if a["intervenant"]})
    conn = db.get_conn()
    nb_csv = conn.execute(
        "SELECT COUNT(*) AS n FROM absences_ximi WHERE source = 'csv'").fetchone()["n"]
    conn.close()
    return {
        "nb_absences_csv": int(nb_csv),
        "acces_ximi": db.get_meta("absences_acces") or "inconnu",
        "erreur_ximi": db.get_meta("absences_erreur") or "",
        "derniere_synchro": db.get_meta("absences_derniere_synchro") or "",
        "seuil_probables": MIN_INTERVENTIONS_JOUR,
        "mois_disponibles": tous_mois,
        "intervenants": tous_interv,
        "ximi": _agreger(ximi_abs, mois, intervenant),
        "probables": _agreger(probables, mois, intervenant),
    }


# ─────────────────────────────────────────────────────────
# Import d'un export CSV des absences (fait depuis Ximi)
# ─────────────────────────────────────────────────────────

def _norm(texte):
    s = unicodedata.normalize("NFKD", str(texte or "")).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


# Mots cherchés dans les en-têtes de colonnes (déjà normalisés : sans accent, minuscules)
COLONNES = {
    "intervenant": ["intervenant", "salarie", "agent", "employe", "collaborateur", "ressource"],
    "nom":         ["nom"],
    "prenom":      ["prenom"],
    "debut":       ["date de debut", "date debut", "debut", "du", "depuis", "date"],
    "fin":         ["date de fin", "date fin", "fin", "au", "jusqu"],
    "motif":       ["motif", "type d absence", "type absence", "type", "nature", "raison", "absence", "libelle"],
}


def _trouver_colonnes(entetes):
    norm = [_norm(e) for e in entetes]
    trouve, pris = {}, set()
    for cle in ["fin", "debut", "prenom", "intervenant", "motif", "nom"]:
        for mot in COLONNES[cle]:
            for i, h in enumerate(norm):
                if i in pris:
                    continue
                if h == mot or h.startswith(mot + " ") or h.endswith(" " + mot) or (len(mot) > 3 and mot in h):
                    trouve[cle] = i
                    pris.add(i)
                    break
            if cle in trouve:
                break
    return trouve


def _date_fr(v):
    s = str(v or "").strip()
    if not s:
        return None
    for fmt in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%d/%m/%y",
                "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(s[:19], fmt)
        except ValueError:
            continue
    return _dt(s)


def importer_csv(contenu, nom_fichier=""):
    """contenu = octets du fichier. Retourne un résumé de l'import."""
    texte = None
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            texte = contenu.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    premiere = texte.splitlines()[0] if texte.strip() else ""
    sep = max([";", ",", "\t"], key=premiere.count)
    lignes = list(csv.reader(io.StringIO(texte), delimiter=sep))
    if len(lignes) < 2:
        raise ValueError("Le fichier est vide.")

    entetes = lignes[0]
    col = _trouver_colonnes(entetes)
    if "debut" not in col or not ({"intervenant", "nom"} & col.keys()):
        raise ValueError(
            "Colonnes non reconnues. Il faut au moins une colonne intervenant (ou nom) et une "
            "colonne date de début. Colonnes trouvées : " + ", ".join(entetes))

    def val(ligne, cle):
        i = col.get(cle)
        return ligne[i].strip() if i is not None and i < len(ligne) else ""

    vu_le = maintenant()
    ajoutees, ignorees = 0, 0
    conn = db.get_conn()
    for ligne in lignes[1:]:
        if not any(c.strip() for c in ligne):
            continue
        nom = val(ligne, "intervenant")
        if not nom:
            nom = ", ".join(x for x in (val(ligne, "nom"), val(ligne, "prenom")) if x)
        debut = _date_fr(val(ligne, "debut"))
        if not nom or not debut:
            ignorees += 1
            continue
        fin = _date_fr(val(ligne, "fin")) or debut
        motif = val(ligne, "motif") or SANS_MOTIF
        cle = f"{_norm(nom)}|{debut:%Y-%m-%d %H:%M}|{fin:%Y-%m-%d %H:%M}|{_norm(motif)}"
        ident = "csv-" + hashlib.sha1(cle.encode()).hexdigest()[:20]
        conn.execute("""
            INSERT INTO absences_ximi (id, agent_id, intervenant, debut, fin, motif, brut, vu_le, source)
            VALUES (?, '', ?, ?, ?, ?, ?, ?, 'csv')
            ON CONFLICT (id) DO UPDATE SET vu_le = excluded.vu_le
        """, (ident, nom, debut.strftime("%Y-%m-%d %H:%M"), fin.strftime("%Y-%m-%d %H:%M"),
              motif, json.dumps(dict(zip(entetes, ligne)), ensure_ascii=False)[:4000], vu_le))
        ajoutees += 1
    conn.commit()
    conn.close()
    return {
        "fichier": nom_fichier,
        "lignes_importees": ajoutees,
        "lignes_ignorees": ignorees,
        "colonnes_utilisees": {k: entetes[i] for k, i in col.items()},
    }


def supprimer_csv():
    conn = db.get_conn()
    conn.execute("DELETE FROM absences_ximi WHERE source = 'csv'")
    conn.commit()
    conn.close()


# ─────────────────────────────────────────────────────────
# Import d'un planning PDF Ximi (« Planning pour la période du ... »)
# Une page = un intervenant et un mois. Les absences sont écrites dans la case
# du jour, ex. « Maladieavecmaintien-Justifiée: » (Ximi colle les mots).
# ─────────────────────────────────────────────────────────

MOIS_NOMS = {"janvier": 1, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6, "juillet": 7,
             "aout": 8, "septembre": 9, "octobre": 10, "novembre": 11, "decembre": 12}

# Mots devant lesquels on remet un espace (Ximi les colle dans le PDF)
MOTS_A_SEPARER = ["avec", "sans", "maintien", "payé", "paye", "solde", "du travail", "de trajet",
                  "enfant", "malade", "parental", "familial", "exceptionnel", "maternité", "paternité",
                  "naissance", "formation", "professionnel", "non ", "autorisée", "rémunérée", "thérapeutique",
                  "d'", "injustifiée", "motif", "personnel", "personnelle", "familiale", "événement", "evenement"]

RE_TITRE = re.compile(r"Planning\s+Interventions\s*-\s*([A-Za-zÀ-ÿ]+)\s+(\d{4})", re.I)
RE_JOUR = re.compile(r"^\d{2}$")
RE_ABSENCE = re.compile(r"^([^\d].*?)-([A-Za-zÀ-ÿ ]+?)\s*:\s*$")


def _joli_motif(brut):
    s = brut.strip()
    for mot in MOTS_A_SEPARER:
        compact = mot.replace(" ", "")
        s = re.sub(r"(?<=[a-zà-ÿ])" + re.escape(compact), " " + mot.strip(), s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:1].upper() + s[1:]


def lire_planning_pdf(contenu):
    """Retourne une liste de {intervenant, jour (date), motif} trouvés dans le PDF."""
    import pdfplumber

    trouves = []
    with pdfplumber.open(io.BytesIO(contenu)) as pdf:
        mois = annee = None
        intervenant = ""
        for page in pdf.pages:
            mots = page.extract_words(keep_blank_chars=True, x_tolerance=1.5, y_tolerance=2)
            titre = next((m for m in mots if RE_TITRE.search(m["text"])), None)
            if titre:
                t = RE_TITRE.search(titre["text"])
                mois = MOIS_NOMS.get(_norm(t.group(1)))
                annee = int(t.group(2))
                # le nom de l'intervenant est la ligne juste sous le titre, à droite
                sous = sorted([m for m in mots if titre["top"] + 5 < m["top"] < titre["top"] + 45
                               and not m["text"].startswith("Date")], key=lambda m: m["top"])
                intervenant = sous[0]["text"].strip() if sous else ""
            if not (mois and annee and intervenant):
                continue

            # numéros des jours (en haut à gauche de chaque case)
            jours = [m for m in mots if RE_JOUR.match(m["text"].strip()) and m["x0"] > 40]
            if not jours:
                continue
            for m in mots:
                txt = m["text"].strip()
                r = RE_ABSENCE.match(txt)
                if not r or re.match(r"^\d{1,2}:\d{2}", txt):
                    continue
                # case = numéro de jour de la même rangée (le plus proche au-dessus)
                # et de la même colonne (le plus proche à gauche)
                au_dessus = [j for j in jours if j["top"] <= m["top"] + 1]
                if not au_dessus:
                    continue
                rangee = max(j["top"] for j in au_dessus)
                candidats = [j for j in au_dessus if abs(j["top"] - rangee) < 2 and j["x0"] <= m["x0"] + 5]
                if not candidats:
                    continue
                num = int(max(candidats, key=lambda j: j["x0"])["text"])
                try:
                    jour = date(annee, mois, num)
                except ValueError:
                    continue
                motif = _joli_motif(r.group(1))
                justif = r.group(2).strip()
                if justif and _norm(justif) != "justifiee":
                    motif += f" ({_joli_motif(justif).lower()})"
                trouves.append({"intervenant": intervenant, "jour": jour, "motif": motif})
    return trouves


def importer_pdf(contenu, nom_fichier=""):
    trouves = lire_planning_pdf(contenu)
    if not trouves:
        raise ValueError("Aucune absence trouvée dans ce PDF. Est-ce bien un planning intervenant exporté de Ximi ?")
    return _enregistrer_jours(trouves, nom_fichier)


def _enregistrer_jours(trouves, nom_fichier):
    vu_le = maintenant()
    conn = db.get_conn()
    for a in trouves:
        j = a["jour"].strftime("%Y-%m-%d")
        cle = f"{_norm(a['intervenant'])}|{j} 00:00|{j} 00:00|{_norm(a['motif'])}"
        ident = "csv-" + hashlib.sha1(cle.encode()).hexdigest()[:20]
        conn.execute("""
            INSERT INTO absences_ximi (id, agent_id, intervenant, debut, fin, motif, brut, vu_le, source)
            VALUES (?, '', ?, ?, ?, ?, ?, ?, 'csv')
            ON CONFLICT (id) DO UPDATE SET vu_le = excluded.vu_le
        """, (ident, a["intervenant"], j + " 00:00", j + " 00:00", a["motif"],
              json.dumps({"fichier": nom_fichier}, ensure_ascii=False), vu_le))
    conn.commit()
    conn.close()
    intervenants = sorted({a["intervenant"] for a in trouves})
    return {
        "fichier": nom_fichier,
        "lignes_importees": len(trouves),
        "lignes_ignorees": 0,
        "colonnes_utilisees": {"intervenant(s)": ", ".join(intervenants),
                               "motifs": ", ".join(sorted({a["motif"] for a in trouves}))},
    }


def enregistrer_absences_lues(absences_lues, nom_fichier=""):
    """Absences déjà lues dans le navigateur (plannings PDF) :
    [{intervenant, jour 'AAAA-MM-JJ', motif brut, justif}]."""
    trouves = []
    for a in absences_lues or []:
        nom = str(a.get("intervenant") or "").strip()
        try:
            jour = date.fromisoformat(str(a.get("jour"))[:10])
        except ValueError:
            continue
        if not nom:
            continue
        motif = _joli_motif(str(a.get("motif") or "")) or SANS_MOTIF
        justif = str(a.get("justif") or "").strip()
        if justif and _norm(justif) != "justifiee":
            motif += f" ({_joli_motif(justif).lower()})"
        trouves.append({"intervenant": nom, "jour": jour, "motif": motif})
    if not trouves:
        raise ValueError("Aucune absence trouvée dans ce PDF. Est-ce bien un planning intervenant exporté de Ximi ?")
    return _enregistrer_jours(trouves, nom_fichier)


def importer_fichier(contenu, nom_fichier=""):
    if nom_fichier.lower().endswith(".pdf") or contenu[:4] == b"%PDF":
        return importer_pdf(contenu, nom_fichier)
    return importer_csv(contenu, nom_fichier)
