-- Schéma de la base indépendante de la station de Gafsa (gafsa.db).
-- L'invariant « places attribuées <= capacité » est garanti par une
-- contrainte CHECK : la base refuse elle-même tout dépassement de capacité.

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
    origine        TEXT    NOT NULL,
    reservation_id INTEGER REFERENCES reservations(id),
    enregistre_le  TEXT    NOT NULL,
    a_bord         INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_passagers_louage ON passagers(louage_id);

CREATE TABLE IF NOT EXISTS historique_departs (
    id                        INTEGER PRIMARY KEY AUTOINCREMENT,
    destination_id            INTEGER NOT NULL REFERENCES destinations(id),
    vehicule_id               INTEGER,
    louage_id                 INTEGER,
    depart_le                 TEXT    NOT NULL,
    arrivee_le                TEXT,
    duree_remplissage_minutes REAL,
    nb_passagers              INTEGER NOT NULL,
    capacite                  INTEGER NOT NULL,
    jour_semaine              INTEGER NOT NULL,
    creneau_heure             INTEGER NOT NULL,
    origine                   TEXT    NOT NULL DEFAULT 'REEL'
);
CREATE INDEX IF NOT EXISTS idx_hist_dest ON historique_departs(destination_id, creneau_heure);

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
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    identifiant       TEXT    NOT NULL UNIQUE,
    mot_de_passe_hash TEXT    NOT NULL,
    nom_complet       TEXT    NOT NULL,
    role              TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS journal_transitions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    louage_id  INTEGER NOT NULL,
    etat_avant TEXT,
    etat_apres TEXT    NOT NULL,
    motif      TEXT,
    horodatage TEXT    NOT NULL
);
