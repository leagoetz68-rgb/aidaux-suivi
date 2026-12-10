# database.py — Gestion de la base PostgreSQL (stockage longitudinal des interventions)
#
# Migré depuis SQLite vers PostgreSQL (Neon) pour éviter la perte de données
# liée au système de fichiers éphémère de Render (plan gratuit).
#
# La couche de compatibilité ci-dessous (Row / _Cursor / _Connection) imite le
# comportement de sqlite3.Row et sqlite3.Connection (accès aux colonnes par
# index ET par nom, conn.execute() en raccourci, conversion automatique des
# placeholders "?" en "%s") afin que le reste du fichier n'ait presque pas eu
# besoin d'être modifié.

import os
import threading
import time
from datetime import datetime
import psycopg2
import psycopg2.extensions

DATABASE_URL = os.environ.get("DATABASE_URL")


class Row:
    """Mime sqlite3.Row : accès par row[0] OU row['colonne'], et dict(row)."""
    __slots__ = ("_keys", "_index", "_values")

    def __init__(self, description, values, _index=None):
        # Les noms de colonnes et leur position sont calculés une seule fois
        # par requête (et partagés par toutes les lignes), pas à chaque ligne.
        if _index is None:
            _index = _index_colonnes(description)
        self._keys, self._index = _index
        self._values = values

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        return self._values[self._index[key]]

    def keys(self):
        return list(self._keys)

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)

    def __repr__(self):
        return repr(dict(zip(self._keys, self._values)))


def _index_colonnes(description):
    keys = [d[0] for d in description]
    index = {}
    for i, k in enumerate(keys):
        index.setdefault(k, i)  # même règle que list.index : 1re colonne de ce nom
    return keys, index


class _Cursor:
    def __init__(self, cur):
        self._cur = cur

    def execute(self, sql, params=None):
        self._cur.execute(sql.replace("?", "%s"), params)
        return self

    def executemany(self, sql, seq):
        self._cur.executemany(sql.replace("?", "%s"), seq)
        return self

    def fetchone(self):
        row = self._cur.fetchone()
        return None if row is None else Row(self._cur.description, row)

    def fetchall(self):
        rows = self._cur.fetchall()
        if not rows:
            return []
        index = _index_colonnes(self._cur.description)
        return [Row(None, row, index) for row in rows]

    @property
    def rowcount(self):
        return self._cur.rowcount


class _Connection:
    def __init__(self, pg_conn):
        self._conn = pg_conn
        self._rendue = False

    def cursor(self):
        return _Cursor(self._conn.cursor())

    def execute(self, sql, params=None):
        return self.cursor().execute(sql, params)

    def executemany(self, sql, seq):
        return self.cursor().executemany(sql, seq)

    def commit(self):
        self._conn.commit()

    def close(self):
        # La connexion n'est plus fermée : elle est remise de côté pour la
        # prochaine requête (voir get_conn). Comme avant, tout ce qui n'a pas
        # été validé par commit() est annulé.
        if self._rendue:
            return
        self._rendue = True
        _rendre(self._conn)


# ─────────────────────────────────────────────────────────
# Réutilisation des connexions
# ─────────────────────────────────────────────────────────
# Ouvrir une connexion à Neon (hébergé à distance, connexion chiffrée) prend
# couramment 0,1 à 0,5 s. Avant, chaque fonction ouvrait la sienne : une page
# en ouvrait souvent 4 à 8. Désormais on garde quelques connexions ouvertes
# (par fil d'exécution, car le serveur du bureau en a plusieurs) et on les
# réutilise. Une fonction qui en appelle une autre pendant qu'elle utilise
# sa connexion reçoit une connexion différente : le comportement est le même
# qu'avant (chaque fonction a sa propre connexion).

_reserve = threading.local()
_MAX_CONNEXIONS_GARDEES = 3
_VERIF_APRES_INACTIVITE = 10  # secondes : au-delà, on vérifie que Neon n'a pas coupé la connexion


def _connexions_libres():
    if not hasattr(_reserve, "libres"):
        _reserve.libres = []
    return _reserve.libres


def _nouvelle_connexion():
    return psycopg2.connect(
        DATABASE_URL,
        connect_timeout=10,
        # Garde la connexion vivante et détecte vite une coupure réseau
        keepalives=1, keepalives_idle=30, keepalives_interval=10, keepalives_count=3,
    )


def _utilisable(pg_conn, inactive_depuis):
    if pg_conn.closed:
        return False
    try:
        if pg_conn.get_transaction_status() != psycopg2.extensions.TRANSACTION_STATUS_IDLE:
            pg_conn.rollback()
        if inactive_depuis > _VERIF_APRES_INACTIVITE:
            # Neon met la base en veille et coupe les connexions inactives :
            # petite vérification avant de réutiliser une vieille connexion.
            cur = pg_conn.cursor()
            cur.execute("SELECT 1")
            cur.fetchone()
            cur.close()
            pg_conn.rollback()
        return True
    except Exception:
        try:
            pg_conn.close()
        except Exception:
            pass
        return False


def _rendre(pg_conn):
    try:
        if pg_conn.closed:
            return
        pg_conn.rollback()
        libres = _connexions_libres()
        if len(libres) < _MAX_CONNEXIONS_GARDEES:
            libres.append((pg_conn, time.monotonic()))
        else:
            pg_conn.close()
    except Exception:
        try:
            pg_conn.close()
        except Exception:
            pass


def get_conn():
    if not DATABASE_URL:
        raise RuntimeError(
            "DATABASE_URL n'est pas défini. Ajoute la variable d'environnement "
            "DATABASE_URL (chaîne de connexion Neon) dans les paramètres Render "
            "(ou dans ton fichier .env en local)."
        )
    libres = _connexions_libres()
    while libres:
        pg_conn, rendue_le = libres.pop()
        if _utilisable(pg_conn, time.monotonic() - rendue_le):
            return _Connection(pg_conn)
    return _Connection(_nouvelle_connexion())


def init_db():
    """Crée les tables si elles n'existent pas."""
    conn = get_conn()
    c = conn.cursor()

    c.execute("""
        CREATE TABLE IF NOT EXISTS interventions (
            id            SERIAL PRIMARY KEY,
            client        TEXT,
            intervenant   TEXT,
            date_prevue   TEXT,      -- ISO 'YYYY-MM-DD HH:MM'
            mois          TEXT,      -- 'YYYY-MM' pour regroupement
            duree         TEXT,
            debut_reel    TEXT,
            fin_reelle    TEXT,
            timing        TEXT,
            diff_minutes  REAL,
            type_probleme TEXT,
            source_file   TEXT,
            imported_at   TEXT,
            UNIQUE(client, intervenant, date_prevue)
        )
    """)
    c.execute("ALTER TABLE interventions ADD COLUMN IF NOT EXISTS commentaire TEXT DEFAULT ''")
    c.execute("ALTER TABLE interventions ADD COLUMN IF NOT EXISTS exclu_relance BOOLEAN DEFAULT FALSE")
    # Nettoyage : les imports CSV enregistraient « NaN » (au lieu de vide) comme type de
    # problème pour les interventions normales, qui étaient alors comptées « à problème ».
    # Seuls ces 4 types sont de vrais problèmes : tout le reste redevient vide.
    c.execute("""
        UPDATE interventions SET type_probleme = NULL
        WHERE type_probleme IS NOT NULL
          AND type_probleme NOT IN ('Manquée', 'Badgeage partiel', 'Trop courte', 'Trop longue')
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS imports (
            id           SERIAL PRIMARY KEY,
            filename     TEXT,
            imported_at  TEXT,
            rows_added   INTEGER,
            rows_skipped INTEGER,
            period_min   TEXT,
            period_max   TEXT
        )
    """)

    # Index utiles pour les requêtes
    c.execute("CREATE INDEX IF NOT EXISTS idx_interv ON interventions(intervenant)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_mois ON interventions(mois)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_type ON interventions(type_probleme)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_date ON interventions(date_prevue)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_client ON interventions(client)")

    c.execute("""
        CREATE TABLE IF NOT EXISTS intervenant_emails (
            intervenant TEXT PRIMARY KEY,
            email       TEXT NOT NULL
        )
    """)
    # L'email reste facultatif désormais : un intervenant peut être exclu des
    # relances sans jamais avoir eu d'adresse email renseignée.
    c.execute("ALTER TABLE intervenant_emails ALTER COLUMN email DROP NOT NULL")
    c.execute("ALTER TABLE intervenant_emails ADD COLUMN IF NOT EXISTS exclu_relance BOOLEAN DEFAULT FALSE")
    # Statut : '' (actif), 'archive' (ne fait plus partie de l'entreprise) ou
    # 'stagiaire' (n'a pas à badger). Les deux sont retirés du classement et
    # ne reçoivent aucune relance.
    c.execute("ALTER TABLE intervenant_emails ADD COLUMN IF NOT EXISTS statut TEXT DEFAULT ''")

    c.execute("""
        CREATE TABLE IF NOT EXISTS rappels_envoyes (
            intervention_id INTEGER PRIMARY KEY,
            envoye_at       TEXT
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS rappel_tokens (
            token           TEXT PRIMARY KEY,
            intervenant     TEXT,
            intervention_ids TEXT,
            created_at      TEXT
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS reponses_badgeage (
            id          SERIAL PRIMARY KEY,
            token       TEXT,
            intervenant TEXT,
            intervention_id INTEGER,
            raison      TEXT,
            commentaire TEXT,
            repondu_at  TEXT
        )
    """)
    c.execute("ALTER TABLE reponses_badgeage ADD COLUMN IF NOT EXISTS intervention_id INTEGER")

    c.execute("""
        CREATE TABLE IF NOT EXISTS meta (
            key   TEXT PRIMARY KEY,
            value TEXT
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS relances_mensuelles (
            intervenant TEXT,
            mois TEXT,
            reponse_recue BOOLEAN DEFAULT FALSE,
            commentaire TEXT DEFAULT '',
            PRIMARY KEY (intervenant, mois)
        )
    """)

    conn.commit()
    conn.close()


def get_meta(key):
    conn = get_conn()
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    conn.close()
    return row["value"] if row else None


def set_meta(key, value):
    conn = get_conn()
    conn.execute("""
        INSERT INTO meta (key, value) VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
    """, (key, value))
    conn.commit()
    conn.close()


def create_rappel_token(intervenant, intervention_ids):
    import secrets
    token = secrets.token_urlsafe(16)
    conn = get_conn()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        "INSERT INTO rappel_tokens (token, intervenant, intervention_ids, created_at) VALUES (?, ?, ?, ?)",
        (token, intervenant, ",".join(str(i) for i in intervention_ids), now),
    )
    conn.commit()
    conn.close()
    return token


def get_rappel_token(token):
    conn = get_conn()
    row = conn.execute("SELECT * FROM rappel_tokens WHERE token = ?", (token,)).fetchone()
    conn.close()
    return dict(row) if row else None


def save_reponse_badgeage(token, intervenant, intervention_id, raison, commentaire):
    conn = get_conn()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        "INSERT INTO reponses_badgeage (token, intervenant, intervention_id, raison, commentaire, repondu_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (token, intervenant, intervention_id, raison, commentaire, now),
    )
    conn.commit()
    conn.close()


def get_interventions_by_ids(ids):
    """Récupère id/client/date_prevue pour une liste d'interventions (pour le questionnaire)."""
    if not ids:
        return []
    conn = get_conn()
    placeholders = ",".join(["?"] * len(ids))
    rows = conn.execute(
        f"SELECT id, client, date_prevue FROM interventions WHERE id IN ({placeholders}) "
        f"ORDER BY date_prevue",
        ids,
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_reponses_badgeage():
    conn = get_conn()
    rows = conn.execute("""
        SELECT r.*, i.client, i.date_prevue
        FROM reponses_badgeage r
        LEFT JOIN interventions i ON i.id = r.intervention_id
        ORDER BY r.repondu_at DESC
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_intervenant_emails():
    conn = get_conn()
    rows = conn.execute("SELECT intervenant, email FROM intervenant_emails ORDER BY intervenant").fetchall()
    conn.close()
    return {r["intervenant"]: r["email"] for r in rows}


def get_intervenants_exclus():
    """
    Renvoie l'ensemble des intervenants exclus en bloc des relances email,
    quel que soit le nombre ou le type de leurs interventions à problème
    (utile pour ceux qui ne badgent jamais mais ne doivent pas être relancés :
    intervenants sortis, en litige suivi autrement, etc.).
    """
    conn = get_conn()
    rows = conn.execute(
        "SELECT intervenant FROM intervenant_emails WHERE COALESCE(exclu_relance, FALSE) "
        "OR COALESCE(statut, '') IN ('archive', 'stagiaire')"
    ).fetchall()
    conn.close()
    return {r["intervenant"] for r in rows}


def set_intervenant_exclusion(intervenant, exclu):
    """Exclut (ou réintègre) un intervenant de toutes les relances email."""
    conn = get_conn()
    conn.execute("""
        INSERT INTO intervenant_emails (intervenant, exclu_relance) VALUES (?, ?)
        ON CONFLICT(intervenant) DO UPDATE SET exclu_relance = excluded.exclu_relance
    """, (intervenant, exclu))
    conn.commit()
    conn.close()


STATUTS_INTERVENANT = ("", "archive", "stagiaire")


def get_intervenant_statuts():
    """{intervenant: 'archive' | 'stagiaire'} pour ceux qui ne sont pas actifs."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT intervenant, statut FROM intervenant_emails "
        "WHERE COALESCE(statut, '') IN ('archive', 'stagiaire')"
    ).fetchall()
    conn.close()
    return {r["intervenant"]: r["statut"] for r in rows}


def set_intervenant_statut(intervenant, statut):
    """Archive un intervenant, le marque stagiaire, ou le remet actif ('')."""
    if statut not in STATUTS_INTERVENANT:
        raise ValueError("statut inconnu")
    conn = get_conn()
    conn.execute("""
        INSERT INTO intervenant_emails (intervenant, statut) VALUES (?, ?)
        ON CONFLICT(intervenant) DO UPDATE SET statut = excluded.statut
    """, (intervenant, statut))
    conn.commit()
    conn.close()


def set_intervenant_email(intervenant, email):
    conn = get_conn()
    conn.execute("""
        INSERT INTO intervenant_emails (intervenant, email) VALUES (?, ?)
        ON CONFLICT(intervenant) DO UPDATE SET email = excluded.email
    """, (intervenant, email))
    conn.commit()
    conn.close()


def get_unnotified_manquees(date_debut=None, date_fin=None):
    """
    Interventions 'Manquée' pour lesquelles aucun rappel n'a encore été envoyé,
    en excluant celles marquées comme "exclues des relances" (commentaire
    interne justificatif) ainsi que celles de tout intervenant globalement
    exclu des relances (voir intervenant_emails.exclu_relance).
    date_debut / date_fin (format 'YYYY-MM-DD') permettent de limiter la
    relance à une période précise (aujourd'hui, cette semaine...) plutôt que
    de reprendre tout l'historique jamais notifié.
    """
    conn = get_conn()
    sql = """
        SELECT i.id, i.intervenant, i.client, i.date_prevue
        FROM interventions i
        LEFT JOIN rappels_envoyes r ON r.intervention_id = i.id
        LEFT JOIN intervenant_emails ie ON ie.intervenant = i.intervenant
        WHERE i.type_probleme = 'Manquée' AND r.intervention_id IS NULL
          AND NOT COALESCE(i.exclu_relance, FALSE)
          AND NOT COALESCE(ie.exclu_relance, FALSE)
          AND COALESCE(ie.statut, '') NOT IN ('archive', 'stagiaire')
    """
    params = []
    if date_debut:
        sql += " AND i.date_prevue >= ?"; params.append(date_debut + " 00:00")
    if date_fin:
        sql += " AND i.date_prevue <= ?"; params.append(date_fin + " 23:59")
    sql += " ORDER BY i.intervenant, i.date_prevue"
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def set_commentaire_anomalie(intervention_id, commentaire, exclu_relance):
    """
    Enregistre un commentaire interne sur une anomalie et indique si elle
    doit être exclue des relances email (elle reste visible dans le
    tableau et les stats).
    """
    conn = get_conn()
    c = conn.cursor()
    c.execute(
        "UPDATE interventions SET commentaire = ?, exclu_relance = ? WHERE id = ?",
        (commentaire, exclu_relance, intervention_id),
    )
    conn.commit()
    n = c.rowcount
    conn.close()
    return n


def marquer_rappel_envoye(intervention_ids):
    if not intervention_ids:
        return
    conn = get_conn()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.executemany(
        "INSERT INTO rappels_envoyes (intervention_id, envoye_at) VALUES (?, ?) "
        "ON CONFLICT (intervention_id) DO NOTHING",
        [(i, now) for i in intervention_ids],
    )
    conn.commit()
    conn.close()


def _build_name_map(conn, column):
    """Map {nom_normalisé: orthographe_canonique} à partir des noms déjà en base."""
    from parser import normalize_name
    rows = conn.execute(
        f"SELECT DISTINCT {column} FROM interventions WHERE {column} IS NOT NULL"
    ).fetchall()
    m = {}
    for r in rows:
        m[normalize_name(r[0])] = r[0]
    return m


def insert_interventions(rows, filename):
    """
    Insère une liste de dicts d'interventions.
    Si une ligne existe déjà (même client + intervenant + date_prevue), ses
    données sont mises à jour avec les nouvelles valeurs (ex : badgeage
    ajouté depuis Ximi après un premier export sans télégestion).
    Canonicalise les noms (fusionne les variantes de casse/accents).
    Retourne (nb_ajoutées, nb_mises_à_jour, period_min, period_max).
    """
    from parser import normalize_name

    conn = get_conn()
    c = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # Cartes de canonicalisation (la première orthographe vue gagne)
    map_interv = _build_name_map(conn, "intervenant")
    map_client = _build_name_map(conn, "client")

    def canon(name, m):
        key = normalize_name(name)
        if key not in m:
            m[key] = name  # première occurrence = référence
        return m[key]

    dates = []
    valeurs = []          # une ligne par intervention distincte
    position = {}         # (client, intervenant, date) -> index dans `valeurs`
    for r in rows:
        r["intervenant"] = canon(r["intervenant"], map_interv)
        r["client"] = canon(r["client"], map_client)
        v = (
            r["client"], r["intervenant"], r["date_prevue"], r["mois"],
            r["duree"], r["debut_reel"], r["fin_reelle"], r["timing"],
            r["diff_minutes"], r["type_probleme"], filename, now
        )
        cle = (r["client"], r["intervenant"], r["date_prevue"])
        if None in cle:
            valeurs.append(v)  # une valeur vide ne crée jamais de doublon en base
        elif cle in position:
            valeurs[position[cle]] = v  # même intervention plus bas dans le fichier : la dernière gagne
        else:
            position[cle] = len(valeurs)
            valeurs.append(v)
        if r["date_prevue"]:
            dates.append(r["date_prevue"])

    # Envoi par paquets de 500 lignes (au lieu d'un aller-retour vers la base
    # par ligne) : un import de plusieurs milliers de lignes passe de plusieurs
    # minutes à quelques secondes.
    from psycopg2.extras import execute_values
    resultats = execute_values(c._cur, """
        INSERT INTO interventions
        (client, intervenant, date_prevue, mois, duree, debut_reel,
         fin_reelle, timing, diff_minutes, type_probleme, source_file, imported_at)
        VALUES %s
        ON CONFLICT (client, intervenant, date_prevue) DO UPDATE SET
            mois=excluded.mois, duree=excluded.duree, debut_reel=excluded.debut_reel,
            fin_reelle=excluded.fin_reelle, timing=excluded.timing,
            diff_minutes=excluded.diff_minutes, type_probleme=excluded.type_probleme,
            source_file=excluded.source_file, imported_at=excluded.imported_at
        RETURNING (xmax = 0) AS was_insert
    """, valeurs, page_size=500, fetch=True) if valeurs else []
    added = sum(1 for (was_insert,) in resultats if was_insert)
    updated = len(rows) - added

    period_min = min(dates) if dates else None
    period_max = max(dates) if dates else None

    c.execute("""
        INSERT INTO imports (filename, imported_at, rows_added, rows_skipped, period_min, period_max)
        VALUES (?,?,?,?,?,?)
    """, (filename, now, added, updated, period_min, period_max))

    conn.commit()
    conn.close()
    return added, updated, period_min, period_max

def query_interventions(intervenant=None, type_probleme=None, mois=None,
                        date_debut=None, date_fin=None, problems_only=False,
                        limit=None, offset=None, client=None):
    """Requête filtrée. Retourne une liste de dicts (lignes)."""
    conn = get_conn()
    c = conn.cursor()

    sql = "SELECT * FROM interventions WHERE 1=1"
    params = []

    if intervenant:
        sql += " AND intervenant = ?"; params.append(intervenant)
    if client:
        sql += " AND client = ?"; params.append(client)
    if type_probleme:
        sql += " AND type_probleme = ?"; params.append(type_probleme)
    if mois:
        sql += " AND mois = ?"; params.append(mois)
    if problems_only:
        sql += " AND type_probleme IS NOT NULL"
    if date_debut:
        sql += " AND date_prevue >= ?"; params.append(date_debut + " 00:00")
    if date_fin:
        sql += " AND date_prevue <= ?"; params.append(date_fin + " 23:59")

    sql += " ORDER BY date_prevue ASC"

    if limit is not None:
        sql += " LIMIT ?"; params.append(limit)
        if offset is not None:
            sql += " OFFSET ?"; params.append(offset)

    rows = [dict(r) for r in c.execute(sql, params).fetchall()]
    conn.close()
    return rows


def count_interventions(intervenant=None, type_probleme=None, mois=None,
                        date_debut=None, date_fin=None, problems_only=False, client=None):
    conn = get_conn()
    c = conn.cursor()
    sql = "SELECT COUNT(*) FROM interventions WHERE 1=1"
    params = []
    if intervenant:
        sql += " AND intervenant = ?"; params.append(intervenant)
    if client:
        sql += " AND client = ?"; params.append(client)
    if type_probleme:
        sql += " AND type_probleme = ?"; params.append(type_probleme)
    if mois:
        sql += " AND mois = ?"; params.append(mois)
    if problems_only:
        sql += " AND type_probleme IS NOT NULL"
    if date_debut:
        sql += " AND date_prevue >= ?"; params.append(date_debut + " 00:00")
    if date_fin:
        sql += " AND date_prevue <= ?"; params.append(date_fin + " 23:59")
    n = c.execute(sql, params).fetchone()[0]
    conn.close()
    return n


def get_stats(intervenant=None, mois=None, date_debut=None, date_fin=None, client=None):
    """Retourne les KPIs (total + comptes par type de problème) sur le périmètre filtré."""
    conn = get_conn()
    c = conn.cursor()

    where = "WHERE 1=1"
    params = []
    if intervenant:
        where += " AND intervenant = ?"; params.append(intervenant)
    if client:
        where += " AND client = ?"; params.append(client)
    if mois:
        where += " AND mois = ?"; params.append(mois)
    if date_debut:
        where += " AND date_prevue >= ?"; params.append(date_debut + " 00:00")
    if date_fin:
        where += " AND date_prevue <= ?"; params.append(date_fin + " 23:59")

    # Une seule lecture de la table (au lieu de trois) : on compte par type
    # de problème, en distinguant les lignes sans problème « non OK ».
    rows = c.execute(
        f"SELECT type_probleme, COALESCE(timing,'') <> 'OK', COUNT(*) "
        f"FROM interventions {where} GROUP BY 1, 2", params
    ).fetchall()
    conn.close()

    total = 0
    na = 0
    counts = {}
    for type_probleme, non_ok, n in rows:
        total += n
        if type_probleme is not None:
            counts[type_probleme] = counts.get(type_probleme, 0) + n
        elif non_ok:
            na += n
    return {
        "total": total,
        "manquees": counts.get("Manquée", 0),
        "partiels": counts.get("Badgeage partiel", 0),
        "courtes": counts.get("Trop courte", 0),
        "longues": counts.get("Trop longue", 0),
        "na": na,
    }


def get_intervenants():
    conn = get_conn()
    rows = conn.execute(
        "SELECT DISTINCT intervenant FROM interventions WHERE intervenant IS NOT NULL "
        "AND intervenant != '' ORDER BY intervenant"
    ).fetchall()
    conn.close()
    return [r[0] for r in rows]


def get_clients():
    conn = get_conn()
    rows = conn.execute(
        "SELECT DISTINCT client FROM interventions WHERE client IS NOT NULL "
        "AND client != '' ORDER BY client"
    ).fetchall()
    conn.close()
    return [r[0] for r in rows]


def get_mois_list():
    """Liste des mois présents (du plus récent au plus ancien)."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT DISTINCT mois FROM interventions WHERE mois IS NOT NULL ORDER BY mois DESC"
    ).fetchall()
    conn.close()
    return [r[0] for r in rows]


def get_global_info():
    """Infos générales pour la page d'accueil."""
    conn = get_conn()
    c = conn.cursor()
    total = c.execute("SELECT COUNT(*) FROM interventions").fetchone()[0]
    nb_interv = c.execute("SELECT COUNT(DISTINCT intervenant) FROM interventions").fetchone()[0]
    nb_clients = c.execute("SELECT COUNT(DISTINCT client) FROM interventions").fetchone()[0]
    nb_mois = c.execute("SELECT COUNT(DISTINCT mois) FROM interventions").fetchone()[0]
    pmin = c.execute("SELECT MIN(date_prevue) FROM interventions").fetchone()[0]
    pmax = c.execute("SELECT MAX(date_prevue) FROM interventions").fetchone()[0]
    conn.close()
    return {
        "total": total, "nb_intervenants": nb_interv, "nb_clients": nb_clients,
        "nb_mois": nb_mois, "period_min": pmin, "period_max": pmax,
    }


def get_imports_history():
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM imports ORDER BY imported_at DESC LIMIT 50"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_monthly_evolution():
    """Évolution par mois : total + comptes de problèmes. Pour graphiques."""
    conn = get_conn()
    rows = conn.execute("""
        SELECT mois,
               COUNT(*) as total,
               SUM(CASE WHEN type_probleme='Manquée' THEN 1 ELSE 0 END) as manquees,
               SUM(CASE WHEN type_probleme='Badgeage partiel' THEN 1 ELSE 0 END) as partiels,
               SUM(CASE WHEN type_probleme='Trop courte' THEN 1 ELSE 0 END) as courtes,
               SUM(CASE WHEN type_probleme='Trop longue' THEN 1 ELSE 0 END) as longues,
               SUM(CASE WHEN type_probleme IS NULL AND COALESCE(timing,'') <> 'OK' THEN 1 ELSE 0 END) as na
        FROM interventions WHERE mois IS NOT NULL
        GROUP BY mois ORDER BY mois
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def clear_all():
    """Vide toute la base (réinitialisation)."""
    conn = get_conn()
    conn.execute("DELETE FROM interventions")
    conn.execute("DELETE FROM imports")
    conn.commit()
    conn.close()


def delete_import(import_id):
    """Supprime un import et toutes les interventions issues de ce fichier."""
    conn = get_conn()
    c = conn.cursor()
    row = c.execute("SELECT filename FROM imports WHERE id = ?", (import_id,)).fetchone()
    if not row:
        conn.close()
        return 0
    filename = row[0]
    n = c.execute("DELETE FROM interventions WHERE source_file = ?", (filename,)).rowcount
    c.execute("DELETE FROM imports WHERE id = ?", (import_id,))
    conn.commit()
    conn.close()
    return n


def delete_intervention(interv_id):
    """Supprime une intervention par son id."""
    conn = get_conn()
    n = conn.execute("DELETE FROM interventions WHERE id = ?", (interv_id,)).rowcount
    conn.commit()
    conn.close()
    return n


def get_all_imports():
    """Tous les imports avec le nombre d'interventions encore présentes."""
    conn = get_conn()
    rows = conn.execute("""
        SELECT i.*,
               (SELECT COUNT(*) FROM interventions v WHERE v.source_file = i.filename) as nb_actuel
        FROM imports i ORDER BY i.imported_at DESC
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ─────────────────────────────────────────────────────────
# Analyses pour rapports (par intervenant, classements)
# ─────────────────────────────────────────────────────────

def stats_par_intervenant(mois=None):
    """
    Stats agrégées par intervenant (optionnellement filtrées sur un mois).
    Retourne une liste de dicts triés par taux de problèmes décroissant.
    """
    conn = get_conn()
    where = "WHERE 1=1"
    params = []
    if mois:
        where += " AND mois = ?"; params.append(mois)

    rows = conn.execute(f"""
        SELECT intervenant,
               COUNT(*) as total,
               SUM(CASE WHEN type_probleme='Manquée' THEN 1 ELSE 0 END) as manquees,
               SUM(CASE WHEN type_probleme='Badgeage partiel' THEN 1 ELSE 0 END) as partiels,
               SUM(CASE WHEN type_probleme='Trop courte' THEN 1 ELSE 0 END) as courtes,
               SUM(CASE WHEN type_probleme='Trop longue' THEN 1 ELSE 0 END) as longues,
               SUM(CASE WHEN type_probleme IS NOT NULL THEN 1 ELSE 0 END) as problemes
        FROM interventions {where}
        GROUP BY intervenant
        ORDER BY intervenant
    """, params).fetchall()
    conn.close()

    out = []
    for r in rows:
        d = dict(r)
        d["taux"] = round(d["problemes"] / d["total"] * 100, 1) if d["total"] else 0
        out.append(d)
    out.sort(key=lambda x: x["taux"], reverse=True)
    return out


def detail_intervenant(intervenant, mois=None):
    """Détail complet d'un intervenant : stats (du mois choisi, sinon de toute la
    période), évolution mensuelle (toujours complète), bénéficiaires les plus
    touchés et dernières anomalies."""
    conn = get_conn()
    filtre_mois = " AND mois = ?" if mois else ""
    params = (intervenant, mois) if mois else (intervenant,)

    glob = conn.execute(f"""
        SELECT COUNT(*) as total,
               SUM(CASE WHEN type_probleme='Manquée' THEN 1 ELSE 0 END) as manquees,
               SUM(CASE WHEN type_probleme='Badgeage partiel' THEN 1 ELSE 0 END) as partiels,
               SUM(CASE WHEN type_probleme='Trop courte' THEN 1 ELSE 0 END) as courtes,
               SUM(CASE WHEN type_probleme='Trop longue' THEN 1 ELSE 0 END) as longues,
               SUM(CASE WHEN type_probleme IS NOT NULL THEN 1 ELSE 0 END) as problemes,
               SUM(CASE WHEN type_probleme IS NULL AND COALESCE(timing,'') <> 'OK' THEN 1 ELSE 0 END) as na,
               COUNT(DISTINCT client) as nb_clients
        FROM interventions WHERE intervenant = ?{filtre_mois}
    """, params).fetchone()

    evo = conn.execute("""
        SELECT mois, COUNT(*) as total,
               SUM(CASE WHEN type_probleme='Manquée' THEN 1 ELSE 0 END) as manquees,
               SUM(CASE WHEN type_probleme='Badgeage partiel' THEN 1 ELSE 0 END) as partiels,
               SUM(CASE WHEN type_probleme='Trop courte' THEN 1 ELSE 0 END) as courtes,
               SUM(CASE WHEN type_probleme='Trop longue' THEN 1 ELSE 0 END) as longues,
               SUM(CASE WHEN type_probleme IS NULL AND COALESCE(timing,'') <> 'OK' THEN 1 ELSE 0 END) as na
        FROM interventions WHERE intervenant = ? AND mois IS NOT NULL
        GROUP BY mois ORDER BY mois
    """, (intervenant,)).fetchall()

    clients = conn.execute(f"""
        SELECT client, COUNT(*) as problemes
        FROM interventions
        WHERE intervenant = ? AND type_probleme IS NOT NULL{filtre_mois}
        GROUP BY client ORDER BY problemes DESC, client LIMIT 5
    """, params).fetchall()

    dernieres = conn.execute(f"""
        SELECT date_prevue, client, type_probleme, diff_minutes
        FROM interventions
        WHERE intervenant = ? AND type_probleme IS NOT NULL{filtre_mois}
        ORDER BY date_prevue DESC LIMIT 5
    """, params).fetchall()

    conn.close()
    g = dict(glob)
    for k in ("manquees", "partiels", "courtes", "longues", "problemes", "na"):
        g[k] = g[k] or 0
    g["taux"] = round(g["problemes"] / g["total"] * 100, 1) if g["total"] else 0
    return {"global": g, "evolution": [dict(r) for r in evo],
            "top_clients": [dict(r) for r in clients],
            "dernieres": [dict(r) for r in dernieres]}


def details_intervenants(noms, mois=None):
    """Même contenu que detail_intervenant(), mais pour toute une liste
    d'intervenants en 4 requêtes au total (au lieu de 4 par intervenant) :
    indispensable pour générer rapidement les fiches du rapport."""
    noms = list(noms)
    if not noms:
        return {}
    conn = get_conn()
    filtre_mois = " AND mois = ?" if mois else ""
    params = [noms] + ([mois] if mois else [])

    glob = conn.execute(f"""
        SELECT intervenant, COUNT(*) as total,
               SUM(CASE WHEN type_probleme='Manquée' THEN 1 ELSE 0 END) as manquees,
               SUM(CASE WHEN type_probleme='Badgeage partiel' THEN 1 ELSE 0 END) as partiels,
               SUM(CASE WHEN type_probleme='Trop courte' THEN 1 ELSE 0 END) as courtes,
               SUM(CASE WHEN type_probleme='Trop longue' THEN 1 ELSE 0 END) as longues,
               SUM(CASE WHEN type_probleme IS NOT NULL THEN 1 ELSE 0 END) as problemes,
               SUM(CASE WHEN type_probleme IS NULL AND COALESCE(timing,'') <> 'OK' THEN 1 ELSE 0 END) as na,
               COUNT(DISTINCT client) as nb_clients
        FROM interventions WHERE intervenant = ANY(?){filtre_mois}
        GROUP BY intervenant
    """, params).fetchall()

    evo = conn.execute("""
        SELECT intervenant, mois, COUNT(*) as total,
               SUM(CASE WHEN type_probleme='Manquée' THEN 1 ELSE 0 END) as manquees,
               SUM(CASE WHEN type_probleme='Badgeage partiel' THEN 1 ELSE 0 END) as partiels,
               SUM(CASE WHEN type_probleme='Trop courte' THEN 1 ELSE 0 END) as courtes,
               SUM(CASE WHEN type_probleme='Trop longue' THEN 1 ELSE 0 END) as longues,
               SUM(CASE WHEN type_probleme IS NULL AND COALESCE(timing,'') <> 'OK' THEN 1 ELSE 0 END) as na
        FROM interventions WHERE intervenant = ANY(?) AND mois IS NOT NULL
        GROUP BY intervenant, mois ORDER BY intervenant, mois
    """, [noms]).fetchall()

    clients = conn.execute(f"""
        SELECT intervenant, client, COUNT(*) as problemes
        FROM interventions
        WHERE intervenant = ANY(?) AND type_probleme IS NOT NULL{filtre_mois}
        GROUP BY intervenant, client
        ORDER BY intervenant, problemes DESC, client
    """, params).fetchall()

    dernieres = conn.execute(f"""
        SELECT intervenant, date_prevue, client, type_probleme, diff_minutes FROM (
            SELECT intervenant, date_prevue, client, type_probleme, diff_minutes,
                   ROW_NUMBER() OVER (PARTITION BY intervenant ORDER BY date_prevue DESC) AS rang
            FROM interventions
            WHERE intervenant = ANY(?) AND type_probleme IS NOT NULL{filtre_mois}
        ) t WHERE rang <= 5
        ORDER BY intervenant, date_prevue DESC
    """, params).fetchall()
    conn.close()

    vide = {"total": 0, "manquees": 0, "partiels": 0, "courtes": 0, "longues": 0,
            "problemes": 0, "na": 0, "nb_clients": 0}
    out = {n: {"global": dict(vide), "evolution": [], "top_clients": [], "dernieres": []} for n in noms}
    for r in glob:
        g = dict(r); n = g.pop("intervenant")
        for k in ("manquees", "partiels", "courtes", "longues", "problemes", "na"):
            g[k] = g[k] or 0
        out[n]["global"] = g
    for r in evo:
        e = dict(r); out[e.pop("intervenant")]["evolution"].append(e)
    for r in clients:
        c = dict(r); n = c.pop("intervenant")
        if len(out[n]["top_clients"]) < 5:
            out[n]["top_clients"].append(c)
    for r in dernieres:
        d = dict(r); out[d.pop("intervenant")]["dernieres"].append(d)
    for d in out.values():
        g = d["global"]
        g["taux"] = round(g["problemes"] / g["total"] * 100, 1) if g["total"] else 0
    return out


def top_clients_problemes(mois=None, limit=10):
    """Clients les plus impactés par des problèmes."""
    conn = get_conn()
    where = "WHERE type_probleme IS NOT NULL"
    params = []
    if mois:
        where += " AND mois = ?"; params.append(mois)
    rows = conn.execute(f"""
        SELECT client, COUNT(*) as problemes
        FROM interventions {where}
        GROUP BY client ORDER BY problemes DESC LIMIT ?
    """, params + [limit]).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def stats_mensuelles_detaillees():
    """Évolution mensuelle avec taux + variation. Pour le suivi mensuel."""
    evo = get_monthly_evolution()
    out = []
    prev_taux = None
    for e in evo:
        probs = e["manquees"] + e["partiels"] + e["courtes"] + e["longues"]
        taux = round(probs / e["total"] * 100, 1) if e["total"] else 0
        variation = None if prev_taux is None else round(taux - prev_taux, 1)
        out.append({**e, "problemes": probs, "taux": taux, "variation": variation})
        prev_taux = taux
    return out


# ─────────────────────────────────────────────────────────
# Alertes critiques (récidive)
# ─────────────────────────────────────────────────────────

def get_recidivistes(seuil=80, min_mois_consecutifs=3):
    """
    Détecte les intervenants en récidive : taux de problèmes mensuel
    >= seuil (%) pendant au moins min_mois_consecutifs mois consécutifs,
    en partant du mois le plus récent.
    Retourne une liste de dicts détaillés, triée par nombre de mois de
    récidive décroissant puis par taux du dernier mois décroissant.
    """
    conn = get_conn()
    rows = conn.execute("""
        SELECT intervenant, mois,
               COUNT(*) as total,
               SUM(CASE WHEN type_probleme IS NOT NULL THEN 1 ELSE 0 END) as problemes
        FROM interventions
        WHERE mois IS NOT NULL AND intervenant IS NOT NULL
        GROUP BY intervenant, mois
        ORDER BY intervenant, mois DESC
    """).fetchall()

    par_intervenant = {}
    for r in rows:
        par_intervenant.setdefault(r["intervenant"], []).append({
            "mois": r["mois"],
            "taux": round(r["problemes"] / r["total"] * 100, 1) if r["total"] else 0,
            "total": r["total"],
            "problemes": r["problemes"],
        })

    emails = get_intervenant_emails()

    result = []
    for nom, mois_liste in par_intervenant.items():
        streak = 0
        for m in mois_liste:
            if m["taux"] >= seuil:
                streak += 1
            else:
                break
        if streak >= min_mois_consecutifs:
            dernier = mois_liste[0]
            glob = conn.execute("""
                SELECT COUNT(*) as total,
                       SUM(CASE WHEN type_probleme IS NOT NULL THEN 1 ELSE 0 END) as problemes
                FROM interventions WHERE intervenant = ?
            """, (nom,)).fetchone()
            result.append({
                "intervenant": nom,
                "streak": streak,
                "taux_dernier_mois": dernier["taux"],
                "dernier_mois": dernier["mois"],
                "total_global": glob["total"],
                "taux_global": round(glob["problemes"] / glob["total"] * 100, 1) if glob["total"] else 0,
                "email": emails.get(nom, ""),
            })

    conn.close()
    result.sort(key=lambda x: (x["streak"], x["taux_dernier_mois"]), reverse=True)
    return result


# ─────────────────────────────────────────────────────────
# Analyses financières et alertes
# ─────────────────────────────────────────────────────────

def impact_financier(mois=None, date_debut=None, date_fin=None):
    """
    Calcule l'impact financier estimé des anomalies.
    - Manquées : durée prévue entière
    - Trop courtes : diff_minutes manquantes
    - Badgeage partiel : 30 min par défaut
    Taux : aide ménagère 12.02€ (<01/06/2026), 12.31€ (≥01/06/2026) / auxiliaire 13€
    """
    from datetime import datetime as dt
    conn = get_conn()
    where = "WHERE type_probleme IS NOT NULL"
    params = []
    if mois:
        where += " AND mois = ?"; params.append(mois)
    if date_debut:
        where += " AND date_prevue >= ?"; params.append(date_debut + " 00:00")
    if date_fin:
        where += " AND date_prevue <= ?"; params.append(date_fin + " 23:59")

    rows = conn.execute(f"""
        SELECT type_probleme, diff_minutes, duree, date_prevue
        FROM interventions {where}
    """, params).fetchall()
    conn.close()

    total_minutes = 0
    detail = {"Manquée": 0, "Trop courte": 0, "Badgeage partiel": 0, "Trop longue": 0}
    cout_detail = {"Manquée": 0.0, "Trop courte": 0.0, "Badgeage partiel": 0.0, "Trop longue": 0.0}

    for r in rows:
        tp, diff, duree, date_str = r[0], r[1], r[2], r[3]
        taux = 12.02
        if date_str:
            try:
                if dt.strptime(date_str[:10], "%Y-%m-%d") >= dt(2026, 6, 1):
                    taux = 12.31
            except Exception:
                pass

        minutes = 0
        if tp == "Manquée":
            try:
                parts = duree.split(":")
                minutes = int(parts[0]) * 60 + int(parts[1])
            except Exception:
                minutes = 60
        elif tp == "Trop courte":
            minutes = abs(diff) if diff else 0
        elif tp == "Badgeage partiel":
            minutes = 30

        detail[tp] = detail.get(tp, 0) + minutes
        cout_detail[tp] = cout_detail.get(tp, 0.0) + round(minutes / 60 * taux, 2)
        total_minutes += minutes

    taux_ref = 12.31
    return {
        "total_minutes": round(total_minutes),
        "total_heures": round(total_minutes / 60, 1),
        "cout_estime": round(sum(cout_detail.values()), 2),
        "taux_horaire": taux_ref,
        "detail_minutes": detail,
        "detail_cout": cout_detail,
    }


def risque_facturation(mois=None):
    """Interventions à risque de facturation incorrecte (Manquées + Badgeage partiel)."""
    conn = get_conn()
    where = "WHERE type_probleme IN ('Manquée', 'Badgeage partiel')"
    params = []
    if mois:
        where += " AND mois = ?"; params.append(mois)
    rows = conn.execute(f"""
        SELECT intervenant, client, date_prevue, type_probleme, duree
        FROM interventions {where}
        ORDER BY type_probleme, date_prevue DESC
    """, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def alertes_cloture(mois=None):
    """Interventions prioritaires à vérifier avant clôture de paie."""
    conn = get_conn()
    where = "WHERE type_probleme IN ('Manquée', 'Badgeage partiel', 'Trop courte')"
    params = []
    if mois:
        where += " AND mois = ?"; params.append(mois)
    rows = conn.execute(f"""
        SELECT intervenant, client, date_prevue, type_probleme, duree, diff_minutes
        FROM interventions {where}
        ORDER BY
            CASE type_probleme
                WHEN 'Manquée' THEN 1
                WHEN 'Badgeage partiel' THEN 2
                WHEN 'Trop courte' THEN 3
            END,
            date_prevue DESC
    """, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def comparaison_periodes(mois1, mois2):
    """Compare deux mois : anomalies, taux, impact financier."""
    def stats_mois(mois):
        conn = get_conn()
        row = conn.execute("""
            SELECT COUNT(*) as total,
                   SUM(CASE WHEN type_probleme='Manquée' THEN 1 ELSE 0 END) as manquees,
                   SUM(CASE WHEN type_probleme='Badgeage partiel' THEN 1 ELSE 0 END) as partiels,
                   SUM(CASE WHEN type_probleme='Trop courte' THEN 1 ELSE 0 END) as courtes,
                   SUM(CASE WHEN type_probleme='Trop longue' THEN 1 ELSE 0 END) as longues
            FROM interventions WHERE mois = ?
        """, (mois,)).fetchone()
        conn.close()
        if not row or row[0] == 0:
            return None
        d = dict(row)
        d["problemes"] = d["manquees"] + d["partiels"] + d["courtes"] + d["longues"]
        d["taux"] = round(d["problemes"] / d["total"] * 100, 1) if d["total"] else 0
        d["mois"] = mois
        impact = impact_financier(mois=mois)
        d["cout_estime"] = impact["cout_estime"]
        d["total_heures"] = impact["total_heures"]
        return d

    s1 = stats_mois(mois1)
    s2 = stats_mois(mois2)
    if not s1 or not s2:
        return {"error": "Données manquantes pour l'un des mois"}
    return {
        "mois1": s1,
        "mois2": s2,
        "variation_taux": round(s2["taux"] - s1["taux"], 1),
        "variation_cout": round(s2["cout_estime"] - s1["cout_estime"], 2),
        "variation_problemes": s2["problemes"] - s1["problemes"],
    }
def impact_financier_par_intervenant(mois=None):
    """Impact financier estimé des anomalies, groupé par intervenant."""
    from datetime import datetime as dt
    conn = get_conn()
    where = "WHERE type_probleme IS NOT NULL"
    params = []
    if mois:
        where += " AND mois = ?"; params.append(mois)

    rows = conn.execute(f"""
        SELECT intervenant, type_probleme, diff_minutes, duree, date_prevue
        FROM interventions {where}
        ORDER BY intervenant
    """, params).fetchall()
    conn.close()

    intervenants = {}
    for r in rows:
        nom = r[0]
        tp, diff, duree, date_str = r[1], r[2], r[3], r[4]

        taux = 12.02
        if date_str:
            try:
                if dt.strptime(date_str[:10], "%Y-%m-%d") >= dt(2026, 6, 1):
                    taux = 12.31
            except Exception:
                pass

        minutes = 0
        if tp == "Manquée":
            try:
                parts = duree.split(":")
                minutes = int(parts[0]) * 60 + int(parts[1])
            except Exception:
                minutes = 60
        elif tp == "Trop courte":
            minutes = abs(diff) if diff else 0
        elif tp == "Badgeage partiel":
            minutes = 30

        if nom not in intervenants:
            intervenants[nom] = {"intervenant": nom, "total_minutes": 0, "cout_estime": 0.0,
                                  "manquees": 0, "partiels": 0, "courtes": 0, "longues": 0}
        intervenants[nom]["total_minutes"] += minutes
        intervenants[nom]["cout_estime"] += round(minutes / 60 * taux, 2)
        if tp == "Manquée": intervenants[nom]["manquees"] += 1
        elif tp == "Badgeage partiel": intervenants[nom]["partiels"] += 1
        elif tp == "Trop courte": intervenants[nom]["courtes"] += 1
        elif tp == "Trop longue": intervenants[nom]["longues"] += 1

    result = list(intervenants.values())
    for r in result:
        r["cout_estime"] = round(r["cout_estime"], 2)
        r["total_heures"] = round(r["total_minutes"] / 60, 1)
    result.sort(key=lambda x: x["cout_estime"], reverse=True)
    return result


# ─────────────────────────────────────────────────────────
# Historique des relances (page Alertes critiques)
# ─────────────────────────────────────────────────────────

def get_historique_relances(intervenant):
    """
    Historique mois par mois des relances de badgeage envoyées à un
    intervenant (déduit de rappels_envoyes + interventions), avec
    indication manuelle si une réponse a été reçue (case à cocher +
    commentaire, remplis à la main après un échange par mail/SMS).
    """
    conn = get_conn()
    rows = conn.execute("""
        SELECT i.mois, COUNT(*) as nb_relances, MAX(r.envoye_at) as derniere_relance
        FROM rappels_envoyes r
        JOIN interventions i ON i.id = r.intervention_id
        WHERE i.intervenant = ? AND i.mois IS NOT NULL
        GROUP BY i.mois
        ORDER BY i.mois DESC
    """, (intervenant,)).fetchall()
    suivi_rows = conn.execute(
        "SELECT mois, reponse_recue, commentaire FROM relances_mensuelles WHERE intervenant = ?",
        (intervenant,),
    ).fetchall()
    conn.close()

    suivi_map = {
        s["mois"]: {"reponse_recue": bool(s["reponse_recue"]), "commentaire": s["commentaire"] or ""}
        for s in suivi_rows
    }

    out = []
    for r in rows:
        info = suivi_map.get(r["mois"], {"reponse_recue": False, "commentaire": ""})
        out.append({
            "mois": r["mois"],
            "nb_relances": r["nb_relances"],
            "derniere_relance": r["derniere_relance"],
            "reponse_recue": info["reponse_recue"],
            "commentaire": info["commentaire"],
        })
    return out


def set_relance_reponse(intervenant, mois, reponse_recue, commentaire):
    """Enregistre manuellement, pour un intervenant et un mois donnés, si une réponse a été reçue suite à la relance (et un commentaire libre)."""
    conn = get_conn()
    conn.execute("""
        INSERT INTO relances_mensuelles (intervenant, mois, reponse_recue, commentaire)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (intervenant, mois) DO UPDATE SET
            reponse_recue = excluded.reponse_recue,
            commentaire = excluded.commentaire
    """, (intervenant, mois, reponse_recue, commentaire))
    conn.commit()
    conn.close()
