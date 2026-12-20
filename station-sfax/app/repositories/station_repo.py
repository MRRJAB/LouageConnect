# -*- coding: utf-8 -*-
"""Couche d'accès aux données de la station de Sfax (requêtes paramétrées)."""
from __future__ import annotations

import sqlite3
from typing import Any, Optional

from app.core import clock
from app.core.db import lire_tous, lire_un

SELECT_LOUAGE = """
SELECT l.id, l.vehicule_id, l.destination_id, l.etat, l.position_file, l.capacite,
       l.places_bloquees, l.places_reservees, l.places_occupees,
       l.cree_le, l.remplissage_debut_le, l.depart_le, l.arrivee_le,
       v.immatriculation, v.modele,
       c.nom  AS chauffeur_nom,
       d.ville AS destination, d.tarif_dt, d.duree_minutes, d.distance_km
FROM louages l
JOIN vehicules v    ON v.id = l.vehicule_id
JOIN destinations d ON d.id = l.destination_id
LEFT JOIN chauffeurs c ON c.id = v.chauffeur_id
"""


# --------------------------------------------------------------------------- #
# Référentiel
# --------------------------------------------------------------------------- #
def destinations(actives_seulement: bool = True) -> list[sqlite3.Row]:
    sql = "SELECT * FROM destinations"
    if actives_seulement:
        sql += " WHERE actif = 1"
    return lire_tous(sql + " ORDER BY ville")


def destination_par_ville(ville: str) -> Optional[sqlite3.Row]:
    return lire_un(
        "SELECT * FROM destinations WHERE lower(ville) = lower(?)", (ville.strip(),)
    )


def destination_par_id(destination_id: int) -> Optional[sqlite3.Row]:
    return lire_un("SELECT * FROM destinations WHERE id = ?", (destination_id,))


def chauffeurs() -> list[sqlite3.Row]:
    return lire_tous("SELECT * FROM chauffeurs ORDER BY nom")


def chauffeur_par_id(chauffeur_id: int) -> Optional[sqlite3.Row]:
    return lire_un("SELECT * FROM chauffeurs WHERE id = ?", (chauffeur_id,))


def vehicules() -> list[sqlite3.Row]:
    return lire_tous(
        """
        SELECT v.*, c.nom AS chauffeur_nom
        FROM vehicules v LEFT JOIN chauffeurs c ON c.id = v.chauffeur_id
        ORDER BY v.immatriculation
        """
    )


def vehicule_par_id(vehicule_id: int) -> Optional[sqlite3.Row]:
    return lire_un(
        """
        SELECT v.*, c.nom AS chauffeur_nom
        FROM vehicules v LEFT JOIN chauffeurs c ON c.id = v.chauffeur_id
        WHERE v.id = ?
        """,
        (vehicule_id,),
    )


# --------------------------------------------------------------------------- #
# Louages
# --------------------------------------------------------------------------- #
def louage(louage_id: int) -> Optional[sqlite3.Row]:
    return lire_un(SELECT_LOUAGE + " WHERE l.id = ?", (louage_id,))


def louages(
    destination: Optional[str] = None,
    etats: Optional[list[str]] = None,
    actifs_seulement: bool = False,
) -> list[sqlite3.Row]:
    clauses: list[str] = []
    params: list[Any] = []
    if destination:
        clauses.append("lower(d.ville) = lower(?)")
        params.append(destination.strip())
    if etats:
        marques = ",".join("?" for _ in etats)
        clauses.append(f"l.etat IN ({marques})")
        params.extend(etats)
    if actifs_seulement:
        clauses.append("l.etat NOT IN ('EN_TRAJET','ARRIVE','INDISPONIBLE')")
    sql = SELECT_LOUAGE
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY d.ville, l.position_file, l.id"
    return lire_tous(sql, params)


def louage_en_remplissage(destination_id: int) -> Optional[sqlite3.Row]:
    return lire_un(
        SELECT_LOUAGE
        + """
        WHERE l.destination_id = ?
          AND l.etat IN ('EN_REMPLISSAGE','PRESQUE_COMPLET','COMPLET','PRET_A_PARTIR')
        ORDER BY l.position_file LIMIT 1
        """,
        (destination_id,),
    )


def prochain_en_attente(conn: sqlite3.Connection, destination_id: int) -> Optional[sqlite3.Row]:
    return conn.execute(
        """
        SELECT * FROM louages
        WHERE destination_id = ? AND etat = 'EN_ATTENTE'
        ORDER BY position_file, id LIMIT 1
        """,
        (destination_id,),
    ).fetchone()


def position_file_max(conn: sqlite3.Connection, destination_id: int) -> int:
    ligne = conn.execute(
        """
        SELECT COALESCE(MAX(position_file), 0) AS m FROM louages
        WHERE destination_id = ? AND etat NOT IN ('EN_TRAJET','ARRIVE')
        """,
        (destination_id,),
    ).fetchone()
    return int(ligne["m"] or 0)


def verrouiller_louage(conn: sqlite3.Connection, louage_id: int) -> Optional[sqlite3.Row]:
    """Relit le louage à l'intérieur d'une transaction en écriture."""
    return conn.execute(
        """
        SELECT l.*, d.ville AS destination, d.tarif_dt, d.duree_minutes
        FROM louages l JOIN destinations d ON d.id = l.destination_id
        WHERE l.id = ?
        """,
        (louage_id,),
    ).fetchone()


def journaliser_transition(
    conn: sqlite3.Connection,
    louage_id: int,
    etat_avant: Optional[str],
    etat_apres: str,
    motif: Optional[str] = None,
) -> None:
    conn.execute(
        """
        INSERT INTO journal_transitions (louage_id, etat_avant, etat_apres, motif, horodatage)
        VALUES (?,?,?,?,?)
        """,
        (louage_id, etat_avant, etat_apres, motif, clock.iso()),
    )


# --------------------------------------------------------------------------- #
# Réservations
# --------------------------------------------------------------------------- #
SELECT_RESERVATION = """
SELECT r.*, d.ville AS destination, d.tarif_dt, l.capacite
FROM reservations r
JOIN louages l      ON l.id = r.louage_id
JOIN destinations d ON d.id = l.destination_id
"""


def reservation_par_code(code: str) -> Optional[sqlite3.Row]:
    return lire_un(SELECT_RESERVATION + " WHERE r.code = ?", (code.strip().upper(),))


def reservation_par_cle_idempotence(cle: str) -> Optional[sqlite3.Row]:
    return lire_un(SELECT_RESERVATION + " WHERE r.cle_idempotence = ?", (cle,))


def reservations_du_louage(louage_id: int) -> list[sqlite3.Row]:
    return lire_tous(
        SELECT_RESERVATION + " WHERE r.louage_id = ? ORDER BY r.id DESC", (louage_id,)
    )


def reservations(
    etats: Optional[list[str]] = None, limite: int = 200
) -> list[sqlite3.Row]:
    sql = SELECT_RESERVATION
    params: list[Any] = []
    if etats:
        marques = ",".join("?" for _ in etats)
        sql += f" WHERE r.etat IN ({marques})"
        params.extend(etats)
    sql += " ORDER BY r.id DESC LIMIT ?"
    params.append(limite)
    return lire_tous(sql, params)


def reservations_a_expirer(conn: sqlite3.Connection, maintenant_iso: str) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            """
            SELECT * FROM reservations
            WHERE etat IN ('TEMPORAIRE','CONFIRMEE')
              AND expire_le IS NOT NULL AND expire_le <= ?
            ORDER BY id
            """,
            (maintenant_iso,),
        ).fetchall()
    )


def places_en_ligne_attribuees(conn: sqlite3.Connection, louage_id: int) -> int:
    ligne = conn.execute(
        """
        SELECT COALESCE(SUM(nb_places), 0) AS total FROM reservations
        WHERE louage_id = ? AND source = 'EN_LIGNE'
          AND etat IN ('TEMPORAIRE','CONFIRMEE','CHECK_IN_EFFECTUE','UTILISEE')
        """,
        (louage_id,),
    ).fetchone()
    return int(ligne["total"] or 0)


# --------------------------------------------------------------------------- #
# Passagers
# --------------------------------------------------------------------------- #
def passagers_du_louage(louage_id: int) -> list[sqlite3.Row]:
    return lire_tous(
        "SELECT * FROM passagers WHERE louage_id = ? ORDER BY id", (louage_id,)
    )


# --------------------------------------------------------------------------- #
# Historique et statistiques
# --------------------------------------------------------------------------- #
def historique_departs(
    destination: Optional[str] = None, limite: int = 100
) -> list[sqlite3.Row]:
    sql = """
    SELECT h.*, d.ville AS destination, v.immatriculation
    FROM historique_departs h
    JOIN destinations d ON d.id = h.destination_id
    LEFT JOIN vehicules v ON v.id = h.vehicule_id
    """
    params: list[Any] = []
    if destination:
        sql += " WHERE lower(d.ville) = lower(?)"
        params.append(destination.strip())
    sql += " ORDER BY h.depart_le DESC LIMIT ?"
    params.append(limite)
    return lire_tous(sql, params)


def arrivees_voyageurs(
    destination_id: int, creneau: Optional[int] = None, jour: Optional[int] = None
) -> list[sqlite3.Row]:
    sql = "SELECT * FROM arrivees_voyageurs WHERE destination_id = ?"
    params: list[Any] = [destination_id]
    if creneau is not None:
        sql += " AND creneau_heure = ?"
        params.append(creneau)
    if jour is not None:
        sql += " AND jour_semaine = ?"
        params.append(jour)
    return lire_tous(sql + " ORDER BY arrive_le", params)


def compter(sql: str, params: tuple = ()) -> int:
    ligne = lire_un(sql, params)
    if ligne is None:
        return 0
    return int(list(ligne)[0] or 0)


# --------------------------------------------------------------------------- #
# Utilisateurs
# --------------------------------------------------------------------------- #
def utilisateur(identifiant: str) -> Optional[sqlite3.Row]:
    return lire_un(
        "SELECT * FROM utilisateurs WHERE identifiant = ?", (identifiant.strip(),)
    )
