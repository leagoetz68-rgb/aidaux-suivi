# app.py — Application de suivi Aid'aux (Flask + SQLite)
import ximi
import ximi_sync
import absences
import io
import os
import tempfile
import time

from flask import Flask, Response, jsonify, render_template, request, send_file, session, redirect, url_for

import database as db
from parser import parse_csv_to_rows
import notifications
import auth

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "aidaux-suivi-secret-2026")
db.init_db()
auth.init_auth_db()
try:
    ximi_sync.init_tables()
except Exception as e:
    print("Tables Ximi non initialisées :", e)
try:
    absences.init_table()
except Exception as e:
    print("Table absences non initialisée :", e)
app.register_blueprint(auth.bp)

# Pages accessibles sans être connecté (connexion, réinitialisation de mot de
# passe, questionnaire public par jeton, endpoint cron).
PAGES_PUBLIQUES = {
    "auth.login", "auth.logout", "auth.oubli", "auth.definir",
    "static", "manifest", "service_worker", "page_questionnaire", "api_cron_rappel_hebdo", "api_cron_ximi_sync",
}

@app.before_request
def check_login():
    if request.endpoint is None or request.endpoint in PAGES_PUBLIQUES:
        return
    if not session.get("user_email"):
        return redirect(url_for("auth.login", next=request.path))
    # Le rappel hebdomadaire n'est vérifié qu'une fois toutes les 10 minutes
    # (et pas à chaque appel de la page), ce qui évite une lecture en base
    # sur chaque requête.
    global _derniere_verif_rappel
    if time.monotonic() - _derniere_verif_rappel > VERIF_RAPPEL_SECONDES:
        _derniere_verif_rappel = time.monotonic()
        try:
            notifications.verifier_et_envoyer_rappel_hebdomadaire()
        except Exception:
            pass  # un échec d'envoi ne doit jamais bloquer la navigation


VERIF_RAPPEL_SECONDES = 600
_derniere_verif_rappel = -VERIF_RAPPEL_SECONDES  # première vérification dès la 1re page

# La connexion, la déconnexion et la réinitialisation du mot de passe sont
# gérées par le blueprint `auth` (voir auth.py).

# Libellés et couleurs des types de problèmes (partagés)
PROBLEM_TYPES = ["Manquée", "Badgeage partiel", "Trop courte", "Trop longue"]

def fmt_date_fr(iso):
    """'2026-05-04 09:00' → '04/05/2026 09:00'."""
    if not iso:
        return ""
    try:
        d, h = iso.split(" ")
        y, m, j = d.split("-")
        return f"{j}/{m}/{y} {h}"
    except Exception:
        return iso

def fmt_diff(val):
    if val is None:
        return ""
    sign = "+" if val >= 0 else ""
    return f"{sign}{val:.0f} min"

# ─────────────────────────────────────────────────────────
# PAGES (rendu serveur)
# ─────────────────────────────────────────────────────────

# --- Application installable (écran d'accueil iPhone / Android) ---
MANIFEST = {
    "name": "Aid'Aux Suivi", "short_name": "Aid'Aux Suivi", "start_url": "/", "scope": "/",
    "display": "standalone", "background_color": "#ffffff", "theme_color": "#1B2A6B", "lang": "fr",
    "icons": [
        {"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
        {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png"},
        {"src": "/static/icons/icon-512-maskable.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
    ],
}

# Service worker minimal : sans cache, tout passe par le réseau (données toujours à jour).
SERVICE_WORKER = """self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', () => {});
"""


@app.route("/manifest.webmanifest")
def manifest():
    import json
    return Response(json.dumps(MANIFEST, ensure_ascii=False), mimetype="application/manifest+json")


@app.route("/sw.js")
def service_worker():
    return Response(SERVICE_WORKER, mimetype="application/javascript", headers={"Cache-Control": "no-cache"})


@app.route("/")
def page_accueil():
    return render_template("accueil.html", page="accueil")

@app.route("/import")
def page_import():
    return render_template("import.html", page="import")

@app.route("/interventions")
def page_interventions():
    return render_template("interventions.html", page="interventions")

@app.route("/intervenants")
def page_intervenants():
    return render_template("intervenants.html", page="intervenants")

@app.route("/absences")
def page_absences():
    return render_template("absences.html", page="absences")


@app.route("/api/absences")
def api_absences():
    mois = request.args.get("mois") or None
    intervenant = request.args.get("intervenant") or None
    return jsonify(absences.statistiques(mois=mois, intervenant=intervenant))


@app.route("/api/absences/sync", methods=["POST"])
def api_absences_sync():
    """Lit les absences dans Ximi (si la clé API y a accès)."""
    if request.args.get("si_besoin") and not absences.synchro_necessaire():
        return jsonify({"ok": True, "deja_a_jour": True})
    try:
        return jsonify(absences.synchroniser())
    except Exception as e:
        return jsonify({"ok": False, "erreur": str(e)[:300]}), 500


@app.route("/api/absences/import", methods=["POST"])
def api_absences_import():
    fichiers = request.files.getlist("file")
    if not fichiers:
        return jsonify({"error": "Aucun fichier fourni"}), 400
    resultats = []
    for f in fichiers:
        try:
            resultats.append(absences.importer_fichier(f.read(), f.filename))
        except Exception as e:
            resultats.append({"fichier": f.filename, "erreur": str(e)[:500]})
    return jsonify({"resultats": resultats})


@app.route("/api/absences/import_pdf_lu", methods=["POST"])
def api_absences_import_pdf_lu():
    """Plannings PDF lus dans le navigateur : on reçoit seulement les absences trouvées."""
    d = request.get_json(silent=True) or {}
    try:
        return jsonify({"resultats": [absences.enregistrer_absences_lues(d.get("absences"), d.get("fichier", ""))]})
    except Exception as e:
        return jsonify({"resultats": [{"fichier": d.get("fichier", ""), "erreur": str(e)[:500]}]})


@app.route("/api/absences/supprimer_csv", methods=["POST"])
def api_absences_supprimer_csv():
    absences.supprimer_csv()
    return jsonify({"ok": True})


@app.route("/alertes")
def page_alertes():
    return render_template("alertes.html", page="alertes")

@app.route("/mensuel")
def page_mensuel():
    return render_template("mensuel.html", page="mensuel")

@app.route("/rapports")
def page_rapports():
    return render_template("rapports.html", page="rapports")

# ─────────────────────────────────────────────────────────
# API
# ─────────────────────────────────────────────────────────

@app.route("/api/upload", methods=["POST"])
def api_upload():
    if "file" not in request.files:
        return jsonify({"error": "Aucun fichier fourni"}), 400

    files = request.files.getlist("file")
    results = []

    for f in files:
        if not f.filename.lower().endswith(".csv"):
            results.append({"filename": f.filename, "error": "Pas un fichier CSV"})
            continue

        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".csv")
        f.save(tmp.name)
        tmp.close()
        try:
            rows = parse_csv_to_rows(tmp.name)
            added, updated, pmin, pmax = db.insert_interventions(rows, f.filename)
            results.append({
                "filename": f.filename,
                "added": added,
                "skipped": updated,
                "period_min": fmt_date_fr(pmin),
                "period_max": fmt_date_fr(pmax),
            })
        except Exception as e:
            results.append({"filename": f.filename, "error": str(e)})
        finally:
            os.unlink(tmp.name)

    return jsonify({"results": results})

@app.route("/api/intervenant_emails", methods=["GET", "POST"])
def api_intervenant_emails():
    if request.method == "POST":
        intervenant = request.json.get("intervenant")
        email = request.json.get("email")
        if not intervenant or not email:
            return jsonify({"error": "intervenant et email requis"}), 400
        db.set_intervenant_email(intervenant, email)
        return jsonify({"ok": True})
    return jsonify(db.get_intervenant_emails())

@app.route("/api/intervenant_exclusion", methods=["GET", "POST"])
def api_intervenant_exclusion():
    """
    Exclusion complète d'un intervenant des relances email (indépendamment
    de ses interventions individuelles) : même s'il ne badge jamais, aucune
    relance ne lui est envoyée tant qu'il est dans cette liste.
    """
    if request.method == "POST":
        intervenant = request.json.get("intervenant")
        exclu = bool(request.json.get("exclu"))
        if not intervenant:
            return jsonify({"error": "intervenant requis"}), 400
        db.set_intervenant_exclusion(intervenant, exclu)
        return jsonify({"ok": True})
    return jsonify(sorted(db.get_intervenants_exclus()))

@app.route("/api/send_reminders", methods=["POST"])
def api_send_reminders():
    from datetime import datetime, timedelta
    body = request.get_json(silent=True) or {}
    date_debut = body.get("date_debut")  # 'YYYY-MM-DD', optionnel
    date_fin = body.get("date_fin")      # 'YYYY-MM-DD', optionnel

    # Par défaut (aucune date fournie) : semaine en cours (lundi → dimanche)
    if not date_debut and not date_fin:
        maintenant = datetime.now()
        lundi = maintenant - timedelta(days=maintenant.weekday())
        dimanche = lundi + timedelta(days=6)
        date_debut = lundi.strftime("%Y-%m-%d")
        date_fin = dimanche.strftime("%Y-%m-%d")

    resultats = notifications.envoyer_rappel_hebdomadaire(date_debut, date_fin)
    return jsonify({"results": resultats, "date_debut": date_debut, "date_fin": date_fin})

# ── Déclenchement automatique depuis un cron externe (GitHub Actions) ──
# Indépendant de la navigation sur le site : une requête planifiée appelle
# cette route chaque jour ; l'envoi ne part réellement que si 7 jours se
# sont écoulés depuis le dernier rappel (logique gérée par notifications.py).

CRON_SECRET = os.environ.get("CRON_SECRET")

@app.route("/api/cron/rappel-hebdo", methods=["POST"])
def api_cron_rappel_hebdo():
    if not CRON_SECRET:
        return jsonify({"error": "CRON_SECRET non configurée côté serveur"}), 500
    secret_recu = request.headers.get("X-Cron-Secret", "")
    if secret_recu != CRON_SECRET:
        return jsonify({"error": "Non autorisé"}), 403
    resultats = notifications.verifier_et_envoyer_rappel_hebdomadaire()
    return jsonify({"declenche": resultats is not None, "results": resultats or []})

# ── Questionnaire de badgeage (accès public via lien envoyé par email) ──

RAISONS_BADGEAGE = [
    "Oubli de badger",
    "Problème technique / appareil",
    "Urgence chez le bénéficiaire",
    "Absence du bénéficiaire",
    "Autre",
]

@app.route("/questionnaire/<token>", methods=["GET", "POST"])
def page_questionnaire(token):
    rappel = db.get_rappel_token(token)
    if not rappel:
        return render_template("questionnaire.html", invalide=True, page="questionnaire")

    ids = [int(i) for i in rappel["intervention_ids"].split(",")] if rappel["intervention_ids"] else []

    if request.method == "POST":
        for iid in ids:
            raison = request.form.get(f"raison_{iid}", "").strip()
            commentaire = request.form.get(f"commentaire_{iid}", "").strip()
            if raison:
                db.save_reponse_badgeage(token, rappel["intervenant"], iid, raison, commentaire)
        return render_template(
            "questionnaire.html", merci=True, intervenant=rappel["intervenant"], page="questionnaire"
        )

    interventions = db.get_interventions_by_ids(ids)
    for it in interventions:
        it["date_prevue_fr"] = fmt_date_fr(it["date_prevue"])
    return render_template(
        "questionnaire.html",
        intervenant=rappel["intervenant"],
        interventions=interventions,
        raisons=RAISONS_BADGEAGE,
        page="questionnaire",
    )

@app.route("/reponses")
def page_reponses():
    return render_template("reponses.html", page="reponses")

@app.route("/api/dernier_envoi_hebdo")
def api_dernier_envoi_hebdo():
    dernier = db.get_meta("dernier_envoi_hebdo")
    return jsonify({"dernier_envoi": fmt_date_fr(dernier) if dernier else None})

@app.route("/api/reponses")
def api_reponses():
    reponses = db.get_reponses_badgeage()
    for r in reponses:
        r["repondu_at"] = fmt_date_fr(r["repondu_at"]) if r.get("repondu_at") else ""
        r["date_prevue"] = fmt_date_fr(r["date_prevue"]) if r.get("date_prevue") else ""
    return jsonify(reponses)

@app.route("/api/accueil")
def api_accueil():
    info = db.get_global_info()
    info["period_min"] = fmt_date_fr(info["period_min"])
    info["period_max"] = fmt_date_fr(info["period_max"])
    stats = db.get_stats()
    evolution = db.get_monthly_evolution()
    imports = db.get_imports_history()[:5]
    for imp in imports:
        imp["imported_at"] = fmt_date_fr(imp["imported_at"])
        imp["period_min"] = fmt_date_fr(imp["period_min"])
        imp["period_max"] = fmt_date_fr(imp["period_max"])
    return jsonify({
        "info": info,
        "stats": stats,
        "evolution": evolution,
        "imports": imports,
    })

@app.route("/api/stats")
def api_stats():
    intervenant = request.args.get("intervenant") or None
    mois = request.args.get("mois") or None
    date_debut = request.args.get("date_debut") or None
    date_fin = request.args.get("date_fin") or None

    client = request.args.get("client") or None
    stats = db.get_stats(intervenant, mois, date_debut, date_fin, client=client)
    total = stats["total"]

    def pct(n):
        return round(n / total * 100, 1) if total else 0

    return jsonify({
        "total": total,
        "manquees": {"count": stats["manquees"], "pct": pct(stats["manquees"])},
        "partiels": {"count": stats["partiels"], "pct": pct(stats["partiels"])},
        "courtes_longues": {
            "count": stats["courtes"] + stats["longues"],
            "pct": pct(stats["courtes"] + stats["longues"]),
        },
    })

@app.route("/api/interventions")
def api_interventions():
    intervenant = request.args.get("intervenant") or None
    type_probleme = request.args.get("type_probleme") or None
    mois = request.args.get("mois") or None
    date_debut = request.args.get("date_debut") or None
    date_fin = request.args.get("date_fin") or None
    client = request.args.get("client") or None
    page = int(request.args.get("page", 1))
    per_page = 25

    total = db.count_interventions(intervenant, type_probleme, mois,
                                   date_debut, date_fin, problems_only=True, client=client)
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = max(1, min(page, total_pages))

    rows = db.query_interventions(
        intervenant, type_probleme, mois, date_debut, date_fin,
        problems_only=True, limit=per_page, offset=(page - 1) * per_page, client=client
    )

    out = []
    for r in rows:
        out.append({
            "id": r["id"],
            "date_prevue": fmt_date_fr(r["date_prevue"]),
            "intervenant": r["intervenant"],
            "client": r["client"],
            "type_probleme": r["type_probleme"],
            "timing": r["timing"],
            "diff_minutes": fmt_diff(r["diff_minutes"]),
            "debut_reel": r["debut_reel"],
            "fin_reelle": r["fin_reelle"],
            "commentaire": r["commentaire"] or "",
            "exclu_relance": bool(r["exclu_relance"]),
        })

    return jsonify({"rows": out, "total": total, "page": page, "total_pages": total_pages})

@app.route("/api/intervenants")
def api_intervenants():
    return jsonify(db.get_intervenants())

@app.route("/api/clients")
def api_clients():
    return jsonify(db.get_clients())

@app.route("/api/mois")
def api_mois():
    return jsonify(db.get_mois_list())

@app.route("/api/export")
def api_export():
    import csv
    intervenant = request.args.get("intervenant") or None
    type_probleme = request.args.get("type_probleme") or None
    mois = request.args.get("mois") or None
    date_debut = request.args.get("date_debut") or None
    date_fin = request.args.get("date_fin") or None

    client = request.args.get("client") or None
    rows = db.query_interventions(intervenant, type_probleme, mois,
                                  date_debut, date_fin, problems_only=True, client=client)

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Date prévue", "Intervenant", "Client", "Type de problème",
                "Timing Ximi", "Diff. (minutes)", "Début réel", "Fin réelle"])
    for r in rows:
        w.writerow([fmt_date_fr(r["date_prevue"]), r["intervenant"], r["client"],
                    r["type_probleme"], r["timing"], fmt_diff(r["diff_minutes"]),
                    r["debut_reel"], r["fin_reelle"]])

    return send_file(
        io.BytesIO(buf.getvalue().encode("utf-8-sig")),
        mimetype="text/csv", as_attachment=True,
        download_name="interventions_problemes.csv",
    )

@app.route("/api/reset", methods=["POST"])
def api_reset():
    db.clear_all()
    return jsonify({"ok": True})

@app.route("/api/imports")
def api_imports():
    imports = db.get_all_imports()
    for i in imports:
        i["period_min"] = fmt_date_fr(i["period_min"])
        i["period_max"] = fmt_date_fr(i["period_max"])
    return jsonify(imports)

@app.route("/api/delete_import", methods=["POST"])
def api_delete_import():
    import_id = request.json.get("id")
    n = db.delete_import(import_id)
    return jsonify({"deleted": n})

@app.route("/api/delete_intervention", methods=["POST"])
def api_delete_intervention():
    interv_id = request.json.get("id")
    n = db.delete_intervention(interv_id)
    return jsonify({"deleted": n})

@app.route("/api/commentaire_anomalie", methods=["POST"])
def api_commentaire_anomalie():
    data = request.json
    interv_id = data.get("id")
    commentaire = (data.get("commentaire") or "").strip()
    exclu_relance = bool(data.get("exclu_relance"))
    n = db.set_commentaire_anomalie(interv_id, commentaire, exclu_relance)
    return jsonify({"updated": n})

# ── Rapports par intervenant ──

@app.route("/api/stats_intervenants")
def api_stats_intervenants():
    mois = request.args.get("mois") or None
    tous = db.stats_par_intervenant(mois=mois)
    statuts = db.get_intervenant_statuts()
    # Archivés et stagiaires : hors classement et hors moyenne
    data = [s for s in tous if s["intervenant"] not in statuts]
    mis_de_cote = [dict(s, statut=statuts[s["intervenant"]]) for s in tous if s["intervenant"] in statuts]
    moyenne = round(sum(s["taux"] for s in data) / len(data), 1) if data else 0
    return jsonify({"intervenants": data, "moyenne_taux": moyenne, "mis_de_cote": mis_de_cote})

@app.route("/api/intervenant_statut", methods=["POST"])
def api_intervenant_statut():
    """Statut d'un intervenant : '' (actif), 'archive' ou 'stagiaire'."""
    intervenant = (request.json or {}).get("intervenant")
    statut = (request.json or {}).get("statut") or ""
    if not intervenant or statut not in db.STATUTS_INTERVENANT:
        return jsonify({"error": "intervenant et statut valides requis"}), 400
    db.set_intervenant_statut(intervenant, statut)
    return jsonify({"ok": True})

@app.route("/api/recidivistes")
def api_recidivistes():
    data = db.get_recidivistes()
    return jsonify({"recidivistes": data})

@app.route("/api/historique_relances")
def api_historique_relances():
    nom = request.args.get("intervenant")
    if not nom:
        return jsonify({"error": "Intervenant manquant"}), 400
    historique = db.get_historique_relances(nom)
    for h in historique:
        h["derniere_relance"] = fmt_date_fr(h["derniere_relance"]) if h["derniere_relance"] else ""
    return jsonify({"historique": historique})


@app.route("/api/relance_reponse", methods=["POST"])
def api_relance_reponse():
    data = request.json
    intervenant = data.get("intervenant")
    mois = data.get("mois")
    reponse_recue = bool(data.get("reponse_recue"))
    commentaire = (data.get("commentaire") or "").strip()
    if not intervenant or not mois:
        return jsonify({"error": "intervenant et mois requis"}), 400
    db.set_relance_reponse(intervenant, mois, reponse_recue, commentaire)
    return jsonify({"ok": True})

@app.route("/api/detail_intervenant")
def api_detail_intervenant():
    nom = request.args.get("intervenant")
    if not nom:
        return jsonify({"error": "Intervenant manquant"}), 400
    return jsonify(db.detail_intervenant(nom))

# ── Suivi mensuel ──

@app.route("/api/mensuel")
def api_mensuel():
    return jsonify({
        "mois": db.stats_mensuelles_detaillees(),
        "top_clients": db.top_clients_problemes(limit=10),
    })

# ── Export PowerPoint ──

@app.route("/api/rapport_pptx")
def api_rapport_pptx():
    import reports
    sections = request.args.get("sections", "synthese,classements,intervenants,mensuel").split(",")
    sections = [s.strip() for s in sections if s.strip()]
    mois = request.args.get("mois") or None
    intervenants = request.args.getlist("intervenant") or None

    fmt = "pdf" if request.args.get("format") == "pdf" else "pptx"

    try:
        buf = reports.generer_rapport(sections, mois=mois, intervenants=intervenants, format=fmt)
    except Exception as e:
        app.logger.exception("Génération du rapport impossible")
        return jsonify({"error": f"{type(e).__name__} : {e}"}), 500
    suffixe = f"_{mois}" if mois else ""
    if fmt == "pdf":
        return send_file(buf, mimetype="application/pdf", as_attachment=True,
                         download_name=f"rapport_aidaux{suffixe}.pdf")
    return send_file(
        buf,
        mimetype="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        as_attachment=True,
        download_name=f"rapport_aidaux{suffixe}.pptx",
    )

if __name__ == "__main__":
    # HOST=0.0.0.0 → accessible depuis le réseau local (mode serveur partagé)
    # HOST non défini → 127.0.0.1 (local uniquement)
    host = os.environ.get("AIDAUX_HOST", "127.0.0.1")
    debug = host == "127.0.0.1"  # pas de mode debug en réseau
    app.run(debug=debug, host=host, port=5000)
# ─────────────────────────────────────────────────────────
# L'onglet « Analyses financières » a été retiré : l'ancienne adresse
# renvoie vers l'accueil (favoris, historique du navigateur).
# ─────────────────────────────────────────────────────────

@app.route("/financier")
def page_financier():
    return redirect(url_for("page_accueil"))

# ─────────────────────────────────────────────────────────
# Synchronisation automatique avec l'API Ximi
# ─────────────────────────────────────────────────────────

def _lancer_synchro_ximi(jours=7):
    cache = ximi_sync.rafraichir_cache(budget_secondes=20)
    resultat = ximi_sync.synchroniser(jours=jours)
    resultat["cache"] = cache
    return resultat


@app.route("/api/ximi/sync", methods=["POST"])
def api_ximi_sync():
    """Bouton « Synchroniser avec Ximi » de la page Import."""
    try:
        jours = int(request.args.get("jours", 7))
        return jsonify(_lancer_synchro_ximi(jours=min(max(jours, 1), 30)))
    except Exception as e:
        return jsonify({"pret": False, "erreur": str(e)[:300]}), 500


@app.route("/api/cron/ximi-sync", methods=["POST"])
def api_cron_ximi_sync():
    """Même synchronisation, déclenchable automatiquement (tâche planifiée)."""
    if not CRON_SECRET:
        return jsonify({"error": "CRON_SECRET non configurée côté serveur"}), 500
    if request.headers.get("X-Cron-Secret", "") != CRON_SECRET:
        return jsonify({"error": "Non autorisé"}), 403
    try:
        return jsonify(_lancer_synchro_ximi())
    except Exception as e:
        return jsonify({"pret": False, "erreur": str(e)[:300]}), 500


# ─────────────────────────────────────────────────────────
# DIAGNOSTIC TEMPORAIRE : l'API Ximi donne-t-elle les absences des intervenants ?
# Ouvrir /diagnostic-absences une fois connecté. Lecture seule. À supprimer ensuite.
# ─────────────────────────────────────────────────────────
@app.route("/diagnostic-absences")
def diagnostic_absences():
    import json
    import time
    from collections import Counter

    t0 = time.time()
    lignes = []

    lignes.append("=== 1) Routes d'absences possibles ===")
    routes = [
        "api/absences", "api/agentAbsences", "api/agents/absences",
        "api/unavailabilities", "api/agentUnavailabilities", "api/agents/unavailabilities",
        "api/leaves", "api/agentLeaves", "api/availabilities", "api/agentAvailabilities",
    ]
    for route in routes:
        try:
            res = ximi.get(route, {"Offset": 0, "Top": 3}, timeout=8)
            lignes.append(f"[OK] {route}")
            lignes.append(json.dumps(res, indent=2, ensure_ascii=False)[:1500])
        except Exception as e:
            lignes.append(f"[--] {route} : {str(e)[:120]}")

    lignes.append("")
    lignes.append("=== 2) Statuts des interventions (1000 premières) ===")
    try:
        res = ximi.get("api/interventions/all", {"Top": 1000, "Offset": 0}, timeout=15)
        items = res.get("Results", [])
        compteur, exemples = Counter(), {}
        for it in items:
            compteur[it.get("Status")] += 1
            exemples.setdefault(it.get("Status"), it)
        for s, n in sorted(compteur.items(), key=lambda x: str(x[0])):
            lignes.append(f"Status {s} : {n} interventions")
        if items:
            lignes.append("Champs d'une intervention : " + ", ".join(sorted(items[0].keys())))
        for s, it in exemples.items():
            if s not in (None, 0):
                lignes.append(f"--- Exemple Status {s} ---")
                lignes.append(json.dumps(it, indent=2, ensure_ascii=False)[:1200])
    except Exception as e:
        lignes.append(f"Erreur : {str(e)[:200]}")

    lignes.append("")
    lignes.append("=== 3) API GraphQL de Ximi ===")
    import requests as _rq
    mots = ("absen", "unavail", "indispo", "leave", "conge", "availab", "holiday")
    requete_types = {"query": "{ __schema { queryType { fields { name } } types { name } } }"}
    trouve = False
    for chemin in ("graphql", "api/graphql", "graphql/v1", "api/graphql/v1"):
        url = f"{ximi.BASE_URL}/{chemin}"
        try:
            r = _rq.post(url, json=requete_types, headers=ximi._headers(), timeout=10)
        except Exception as e:
            lignes.append(f"[--] {chemin} : {str(e)[:120]}")
            continue
        if r.status_code == 404:
            lignes.append(f"[--] {chemin} : 404 (n'existe pas)")
            continue
        lignes.append(f"[{r.status_code}] {chemin}")
        try:
            data = r.json()
        except ValueError:
            lignes.append("  réponse non JSON : " + r.text[:300])
            continue
        schema = ((data or {}).get("data") or {}).get("__schema")
        if not schema:
            lignes.append("  " + json.dumps(data, ensure_ascii=False)[:600])
            continue
        trouve = True
        champs = [f["name"] for f in ((schema.get("queryType") or {}).get("fields") or [])]
        types = [t["name"] for t in schema.get("types") or [] if not t["name"].startswith("__")]
        lignes.append(f"  {len(champs)} requêtes disponibles, {len(types)} types")
        utiles = [n for n in champs + types if any(m in n.lower() for m in mots)]
        lignes.append("  Liés aux absences : " + (", ".join(sorted(set(utiles))) or "aucun"))
        lignes.append("  Requêtes : " + ", ".join(sorted(champs))[:3000])
        for nom in sorted(set(n for n in champs if any(m in n.lower() for m in mots)))[:4]:
            q = {"query": "{ %s(first: 2) { nodes { id } } }" % nom}
            try:
                r2 = _rq.post(url, json=q, headers=ximi._headers(), timeout=10)
                lignes.append(f"  Test {nom} : [{r2.status_code}] " + r2.text[:500])
            except Exception as e:
                lignes.append(f"  Test {nom} : {str(e)[:120]}")
        break
    if not trouve:
        lignes.append("Aucune API GraphQL lisible trouvée avec cette clé.")

    lignes.append("")
    lignes.append(f"(terminé en {time.time() - t0:.1f} s)")
    return Response("\n".join(lignes), mimetype="text/plain; charset=utf-8")
