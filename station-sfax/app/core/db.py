# -*- coding: utf-8 -*-
"""Accès SQLite de la station de Sfax.

Points importants :
 * mode WAL + `BEGIN IMMEDIATE` : les écritures concurrentes sont sérialisées,
   ce qui permet de tester réellement la réservation simultanée de la dernière
   place sans dépassement de capacité ;
 * contraintes CHECK : l'invariant « places attribuées <= capacité » est garanti
   par la base elle-même, pas uniquement par le code applicatif ;
 * requêtes exclusivement paramétrées (protection contre les injections SQL).
"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from typing import Any, Iterator, Optional, Sequence

from app.core.config import parametres

_local = threading.local()

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS chauffeurs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    nom             TEXT    NOT NULL,
    telephone       TEXT    NOT NULL,
    numero_permis   TEXT    NOT NULL UNIQUE,
    actif           INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS destinations (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ville           TEXT    NOT NULL UNIQUE,
    distance_km     REAL    NOT NULL CHECK (distance_km > 0),
    duree_minutes   INTEGER NOT NULL CHECK (duree_minutes > 0),
    tarif_dt        REAL    NOT NULL CHECK (tarif_dt > 0),
    actif           INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS vehicules (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    immatriculation TEXT    NOT NULL UNIQUE,
    modele          TEXT    NOT NULL,
    capacite        INTEGER NOT NULL CHECK (capacite BETWEEN 1 AND 20),
    chauffeur_id    INTEGER REFERENCES chauffeurs(id),
    actif           INTEGER NOT NULL DEFAULT 1
);

-- Un « louage » est l'instance d'un véhicule positionné dans la file d'attente
-- d'une destination donnée. C'est l'unité réservable.
CREATE TABLE IF NOT EXISTS louages (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    vehicule_id          INTEGER NOT NULL REFERENCES vehicules(id),
    destination_id       INTEGER NOT NULL REFERENCES destinations(id),
    etat                 TEXT    NOT NULL,
    position_file        INTEGER NOT NULL,
    capacite             INTEGER NOT NULL CHECK (capacite > 0),
    places_bloquees      INTEGER NOT NULL DEFAULT 0 CHECK (places_bloquees >= 0),
    places_reservees     INTEGER NOT NULL DEFAULT 0 CHECK (places_reservees >= 0),
    places_occupees      INTEGER NOT NULL DEFAULT 0 CHECK (places_occupees >= 0),
    cree_le              TEXT    NOT NULL,
    remplissage_debut_le TEXT,
    depart_le            TEXT,
    arrivee_le           TEXT,
    CHECK (places_bloquees + places_reservees + places_occupees <= capacite)
);
CREATE INDEX IF NOT EXISTS idx_louages_dest ON louages(destination_id, etat, position_file);

CREATE TABLE IF NOT EXISTS reservations (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    code             TEXT    NOT NULL UNIQUE,
    louage_id        INTEGER NOT NULL REFERENCES louages(id),
    nom_passager     TEXT    NOT NULL,
    telephone        TEXT,
    nb_places        INTEGER NOT NULL CHECK (nb_places > 0),
    etat             TEXT    NOT NULL,
    source           TEXT    NOT NULL DEFAULT 'EN_LIGNE',
    cle_idempotence  TEXT    UNIQUE,
    correlation_id   TEXT,
    cree_le          TEXT    NOT NULL,
    expire_le        TEXT,
    confirme_le      TEXT,
    checkin_le       TEXT,
    cloture_le       TEXT,
    motif            TEXT
);
CREATE INDEX IF NOT EXISTS idx_reservations_etat ON reservations(etat, expire_le);
CREATE INDEX IF NOT EXISTS idx_reservations_louage ON reservations(louage_id);

CREATE TABLE IF NOT EXISTS passagers (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    louage_id      INTEGER NOT NULL REFERENCES louages(id),
    nom            TEXT    NOT NULL,
    nb_places      INTEGER NOT NULL DEFAULT 1 CHECK (nb_places > 0),
    origine        TEXT    NOT NULL,              -- PHYSIQUE | RESERVATION
    reservation_id INTEGER REFERENCES reservations(id),
    enregistre_le  TEXT    NOT NULL,
    a_bord         INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_passagers_louage ON passagers(louage_id);

CREATE TABLE IF NOT EXISTS historique_departs (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    destination_id           INTEGER NOT NULL REFERENCES destinations(id),
    vehicule_id              INTEGER,
    louage_id                INTEGER,
    depart_le                TEXT    NOT NULL,
    arrivee_le               TEXT,
    duree_remplissage_minutes REAL,
    nb_passagers             INTEGER NOT NULL,
    capacite                 INTEGER NOT NULL,
    jour_semaine             INTEGER NOT NULL,
    creneau_heure            INTEGER NOT NULL,
    origine                  TEXT    NOT NULL DEFAULT 'REEL'
);
CREATE INDEX IF NOT EXISTS idx_hist_dest ON historique_departs(destination_id, creneau_heure);

-- Historique des arrivées de voyageurs : base statistique du taux d'arrivée.
CREATE TABLE IF NOT EXISTS arrivees_voyageurs (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    destination_id INTEGER NOT NULL REFERENCES destinations(id),
    nb_places      INTEGER NOT NULL DEFAULT 1,
    arrive_le      TEXT    NOT NULL,
    jour_semaine   INTEGER NOT NULL,
    creneau_heure  INTEGER NOT NULL,
    origine        TEXT    NOT NULL DEFAULT 'REEL'
);
CREATE INDEX IF NOT EXISTS idx_arrivees ON arrivees_voyageurs(destination_id, creneau_heure);

-- File d'attente sortante des événements métier (webhooks).
CREATE TABLE IF NOT EXISTS evenements (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id              TEXT    NOT NULL UNIQUE,
    type                  TEXT    NOT NULL,
    payload               TEXT    NOT NULL,
    correlation_id        TEXT,
    cree_le               TEXT    NOT NULL,
    envoye                INTEGER NOT NULL DEFAULT 0,
    tentatives            INTEGER NOT NULL DEFAULT 0,
    derniere_tentative_le TEXT,
    derniere_erreur       TEXT
);
CREATE INDEX IF NOT EXISTS idx_evenements_envoye ON evenements(envoye, id);

CREATE TABLE IF NOT EXISTS utilisateurs (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    identifiant        TEXT    NOT NULL UNIQUE,
    mot_de_passe_hash  TEXT    NOT NULL,
    nom_complet        TEXT    NOT NULL,
    role               TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS journal_transitions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    louage_id   INTEGER NOT NULL,
    etat_avant  TEXT,
    etat_apres  TEXT    NOT NULL,
    motif       TEXT,
    horodatage  TEXT    NOT NULL
);
"""


def connexion() -> sqlite3.Connection:
    """Connexion SQLite propre au thread courant."""
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(
            str(parametres.base_de_donnees),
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


def initialiser_schema() -> None:
    conn = connexion()
    conn.executescript(SCHEMA)


def reinitialiser_donnees() -> None:
    """Vide les tables métier (opération d'administration protégée)."""
    with transaction() as conn:
        for table in (
            "journal_transitions",
            "evenements",
            "arrivees_voyageurs",
            "historique_departs",
            "passagers",
            "reservations",
            "louages",
            "vehicules",
            "destinations",
            "chauffeurs",
            "utilisateurs",
        ):
            conn.execute(f"DELETE FROM {table}")
        conn.execute("DELETE FROM sqlite_sequence")
