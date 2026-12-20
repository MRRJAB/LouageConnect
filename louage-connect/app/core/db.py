# -*- coding: utf-8 -*-
"""Base de données propre à LouageConnect.

Cette base ne contient **aucune donnée appartenant aux stations** : ni louage,
ni place, ni destination, ni tarif. La plateforme ne possède pas les places ;
elle ne mémorise que ce qui lui appartient en propre :

* les voyageurs inscrits sur la plateforme ;
* les workflows d'orchestration (Saga) et leurs étapes, pour pouvoir reprendre
  ou compenser après un redémarrage ;
* les références des réservations détenues par les stations (le code et la
  station, pas la place) ;
* le journal technique des appels de services Web, qui alimente le tableau de
  bord de supervision ;
* les événements reçus des stations par webhook, dédoublonnés ;
* les intentions de voyage, pour l'analyse de la demande non satisfaite.

LouageConnect n'ouvre jamais les fichiers ``gafsa.db`` ou ``sfax.db``.
"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from typing import Any, Iterator, Optional, Sequence

from app.core.config import PARAMETRES

_local = threading.local()

SCHEMA = """
PRAGMA foreign_keys = ON;

-- --------------------------------------------------------------------------
-- Voyageurs de la plateforme
-- --------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS voyageurs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    identifiant     TEXT    NOT NULL UNIQUE,
    nom_complet     TEXT    NOT NULL,
    telephone       TEXT,
    mot_de_passe    TEXT    NOT NULL,
    role            TEXT    NOT NULL DEFAULT 'VOYAGEUR',
    cree_le         TEXT    NOT NULL,
    actif           INTEGER NOT NULL DEFAULT 1
);

-- --------------------------------------------------------------------------
-- Workflows d'orchestration (Saga)
-- --------------------------------------------------------------------------
-- Un workflow correspond à une demande de voyage : un segment direct ou deux
-- segments avec correspondance. Son état est persistant pour qu'un
-- redémarrage de la plateforme n'abandonne jamais une réservation à moitié
-- posée chez un partenaire.
CREATE TABLE IF NOT EXISTS workflows (
    id                  TEXT    PRIMARY KEY,           -- wf-xxxxxxxx
    correlation_id      TEXT    NOT NULL UNIQUE,
    cle_idempotence     TEXT    UNIQUE,
    type                TEXT    NOT NULL,              -- DIRECT | COMPOSE
    etat                TEXT    NOT NULL,              -- voir modele/workflow.py
    voyageur_id         INTEGER REFERENCES voyageurs(id),
    nom_passager        TEXT    NOT NULL,
    telephone           TEXT,
    nb_places           INTEGER NOT NULL CHECK (nb_places BETWEEN 1 AND 4),
    ville_depart        TEXT    NOT NULL,
    ville_arrivee       TEXT    NOT NULL,
    itineraire_json     TEXT    NOT NULL,              -- itinéraire demandé
    resultat_json       TEXT,                          -- réservations obtenues
    echec_code          TEXT,
    echec_message       TEXT,
    compensation_etat   TEXT,                          -- NON_REQUISE | REUSSIE | PARTIELLE | IMPOSSIBLE
    cree_le             TEXT    NOT NULL,
    maj_le              TEXT    NOT NULL,
    echeance_le         TEXT,
    termine_le          TEXT
);

CREATE INDEX IF NOT EXISTS idx_workflows_etat ON workflows(etat);

-- Chaque étape est une action élémentaire sur une station, avec sa
-- compensation associée. L'ordre est celui de l'exécution.
CREATE TABLE IF NOT EXISTS etapes_workflow (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    workflow_id         TEXT    NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
    rang                INTEGER NOT NULL,
    station_id          TEXT    NOT NULL,
    protocole           TEXT    NOT NULL,
    operation           TEXT    NOT NULL,
    action              TEXT    NOT NULL,              -- RESERVER | CONFIRMER | ANNULER
    etat                TEXT    NOT NULL,              -- A_FAIRE | EN_COURS | REUSSIE | ECHOUEE | COMPENSEE | COMPENSATION_IMPOSSIBLE | IGNOREE
    cle_idempotence     TEXT,
    requete_json        TEXT,
    reponse_json        TEXT,
    reference_station   TEXT,                           -- code de réservation obtenu
    tentatives          INTEGER NOT NULL DEFAULT 0,
    duree_ms            REAL,
    erreur_cause        TEXT,
    erreur_message      TEXT,
    cree_le             TEXT    NOT NULL,
    maj_le              TEXT    NOT NULL,
    UNIQUE (workflow_id, rang)
);

CREATE INDEX IF NOT EXISTS idx_etapes_workflow ON etapes_workflow(workflow_id, rang);

-- --------------------------------------------------------------------------
-- Références des réservations détenues par les stations
-- --------------------------------------------------------------------------
-- La place reste la propriété de la station : on ne mémorise ici que de quoi
-- la retrouver et en suivre l'état connu, toujours rafraîchi par appel du
-- service Web de la station.
CREATE TABLE IF NOT EXISTS reservations_suivies (
    code                TEXT    PRIMARY KEY,
    station_id          TEXT    NOT NULL,
    workflow_id         TEXT    REFERENCES workflows(id) ON DELETE SET NULL,
    louage_id           TEXT    NOT NULL,
    segment             INTEGER NOT NULL DEFAULT 1,
    ville_depart        TEXT    NOT NULL,
    ville_arrivee       TEXT    NOT NULL,
    nb_places           INTEGER NOT NULL,
    etat_connu          TEXT    NOT NULL,
    tarif_total_dt      REAL    NOT NULL,
    cree_le             TEXT    NOT NULL,
    maj_le              TEXT    NOT NULL,
    expire_le           TEXT
);

CREATE INDEX IF NOT EXISTS idx_reservations_workflow
    ON reservations_suivies(workflow_id);

-- --------------------------------------------------------------------------
-- Journal technique des appels de services Web
-- --------------------------------------------------------------------------
-- Trace réelle de chaque appel SOAP ou REST : utilisée par le tableau de bord
-- technique. Les durées sont mesurées, jamais estimées.
CREATE TABLE IF NOT EXISTS journal_appels (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    correlation_id      TEXT,
    workflow_id         TEXT,
    station_id          TEXT    NOT NULL,
    protocole           TEXT    NOT NULL,              -- SOAP | REST
    operation           TEXT    NOT NULL,
    adresse             TEXT    NOT NULL,
    tentative           INTEGER NOT NULL DEFAULT 1,
    succes              INTEGER NOT NULL,
    statut_http         INTEGER,
    cause               TEXT,
    code_station        TEXT,
    message            TEXT,
    duree_ms            REAL    NOT NULL,
    taille_requete      INTEGER,
    taille_reponse      INTEGER,
    requete_brute       TEXT,
    reponse_brute       TEXT,
    horodatage          TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_journal_horodatage ON journal_appels(horodatage);
CREATE INDEX IF NOT EXISTS idx_journal_correlation ON journal_appels(correlation_id);

-- --------------------------------------------------------------------------
-- Événements reçus des stations (webhooks), dédoublonnés
-- --------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS evenements_recus (
    event_id        TEXT    PRIMARY KEY,               -- identifiant fourni par la station
    station_id      TEXT    NOT NULL,
    type            TEXT    NOT NULL,
    correlation_id  TEXT,
    payload_json    TEXT    NOT NULL,
    recu_le         TEXT    NOT NULL,
    traite_le       TEXT,
    rejoue          INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_evenements_recus_le ON evenements_recus(recu_le);

-- Notifications destinées aux voyageurs (diffusées aussi par WebSocket).
CREATE TABLE IF NOT EXISTS notifications (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    destinataire    TEXT    NOT NULL,                  -- identifiant voyageur ou '*'
    canal           TEXT    NOT NULL DEFAULT 'VOYAGEUR',
    type            TEXT    NOT NULL,
    titre           TEXT    NOT NULL,
    message         TEXT    NOT NULL,
    payload_json    TEXT,
    correlation_id  TEXT,
    cree_le         TEXT    NOT NULL,
    lu_le           TEXT
);

CREATE INDEX IF NOT EXISTS idx_notifications_destinataire
    ON notifications(destinataire, cree_le);

-- --------------------------------------------------------------------------
-- Analyse de la demande
-- --------------------------------------------------------------------------
-- Recherches effectuées et intentions non satisfaites : la plateforme sait ce
-- que les voyageurs ont cherché, y compris quand aucune offre n'existait.
CREATE TABLE IF NOT EXISTS recherches (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    correlation_id      TEXT,
    ville_depart        TEXT    NOT NULL,
    ville_arrivee       TEXT    NOT NULL,
    nb_places           INTEGER NOT NULL,
    nb_itineraires      INTEGER NOT NULL,
    nb_directs          INTEGER NOT NULL,
    nb_composes         INTEGER NOT NULL,
    satisfaite          INTEGER NOT NULL,
    duree_ms            REAL,
    jour_semaine        INTEGER NOT NULL,
    creneau_heure       INTEGER NOT NULL,
    horodatage          TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_recherches_od ON recherches(ville_depart, ville_arrivee);

CREATE TABLE IF NOT EXISTS intentions (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    ville_depart        TEXT    NOT NULL,
    ville_arrivee       TEXT    NOT NULL,
    nb_places           INTEGER NOT NULL,
    motif               TEXT    NOT NULL,              -- AUCUNE_OFFRE | COMPLET | ATTENTE_TROP_LONGUE | ABANDON
    details_json        TEXT,
    correlation_id      TEXT,
    jour_semaine        INTEGER NOT NULL,           -- au moment de la déclaration
    creneau_heure       INTEGER NOT NULL,           -- au moment de la déclaration
    -- Date et créneau *souhaités* par le voyageur, quand il les précise.
    -- Distincts de l'instant de déclaration : une intention exprimée ce soir
    -- peut porter sur demain matin, et c'est cela qui intéresse l'agent.
    date_souhaitee      TEXT,
    creneau_souhaite    INTEGER,
    horodatage          TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_intentions_od ON intentions(ville_depart, ville_arrivee);
"""

#: Colonnes ajoutées après la première version du schéma. SQLite ne les
#: crée pas avec « CREATE TABLE IF NOT EXISTS » sur une base déjà présente :
#: elles sont ajoutées ici, sans toucher aux données existantes.
AJOUTS_DE_COLONNES = (
    ("intentions", "date_souhaitee", "TEXT"),
    ("intentions", "creneau_souhaite", "INTEGER"),
)


def _appliquer_ajouts_de_colonnes() -> None:
    conn = connexion()
    for table, colonne, type_sql in AJOUTS_DE_COLONNES:
        existantes = {ligne["name"] for ligne
                      in conn.execute(f"PRAGMA table_info({table})")}
        if colonne not in existantes:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {colonne} {type_sql}")
    # Index posé après coup : sur une base déjà créée, les colonnes
    # n'existent qu'une fois les ajouts ci-dessus appliqués.
    conn.execute("CREATE INDEX IF NOT EXISTS idx_intentions_quand "
                 "ON intentions(date_souhaitee, creneau_souhaite)")


def connexion() -> sqlite3.Connection:
    """Connexion SQLite propre au thread courant."""
    conn = getattr(_local, "conn", None)
    if conn is None:
        PARAMETRES.repertoire_base().mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(
            str(PARAMETRES.chemin_base),
            timeout=15.0,
            isolation_level=None,  # transactions pilotées explicitement
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 15000")
        conn.execute("PRAGMA synchronous = NORMAL")
        _local.conn = conn
    return conn


def fermer() -> None:
    conn = getattr(_local, "conn", None)
    if conn is not None:
        conn.close()
        _local.conn = None


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    """Transaction atomique en écriture (verrou immédiat)."""
    conn = connexion()
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def lire_tous(sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
    return list(connexion().execute(sql, params).fetchall())


def lire_un(sql: str, params: Sequence[Any] = ()) -> Optional[sqlite3.Row]:
    return connexion().execute(sql, params).fetchone()


def ecrire(sql: str, params: Sequence[Any] = ()) -> int:
    """Écriture isolée (crée sa propre transaction)."""
    with transaction() as conn:
        curseur = conn.execute(sql, params)
        return curseur.lastrowid or curseur.rowcount


def initialiser_schema() -> None:
    connexion().executescript(SCHEMA)
    _appliquer_ajouts_de_colonnes()


TABLES = (
    "intentions",
    "recherches",
    "notifications",
    "evenements_recus",
    "journal_appels",
    "reservations_suivies",
    "etapes_workflow",
    "workflows",
    "voyageurs",
)


def reinitialiser_donnees(conserver_voyageurs: bool = False) -> dict[str, Any]:
    """Vide les tables de la plateforme (opération d'administration protégée)."""
    supprimees: dict[str, Any] = {}
    with transaction() as conn:
        for table in TABLES:
            if conserver_voyageurs and table == "voyageurs":
                continue
            avant = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            conn.execute(f"DELETE FROM {table}")
            supprimees[table] = avant
    return supprimees
