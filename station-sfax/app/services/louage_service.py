# -*- coding: utf-8 -*-
"""Cycle de vie des louages, files d'attente et comptabilité des places.

Comptabilité d'un louage (invariant garanti aussi par la base) :

    capacite = places_libres
             + places_bloquees   (réservations TEMPORAIRE)
             + places_reservees  (réservations CONFIRMEE, voyageur attendu)
             + places_occupees   (passagers physiquement présents)

`places_occupees` regroupe les voyageurs réellement présents : passagers
enregistrés au guichet et détenteurs d'une réservation ayant fait leur
check-in. Un véhicule « COMPLET » (toutes les places attribuées) est donc
distinct d'un véhicule « PRET_A_PARTIR » (tous les passagers sont là).
"""
from __future__ import annotations

import math
import sqlite3
from typing import Any, Optional

from app.core import clock
from app.core.config import parametres
from app.core.db import transaction
from app.core.errors import ConflitEtat, RessourceIntrouvable
from app.models.enums import (
    ETATS_RESERVABLES,
    EtatLouage,
    EtatReservation,
    TypeEvenement,
    transition_louage_autorisee,
)
from app.repositories import station_repo as repo
from app.services import evenements

REGLES = parametres.regles


# --------------------------------------------------------------------------- #
# Identifiants globaux
# --------------------------------------------------------------------------- #
def id_global(local_id: int) -> str:
    return f"{parametres.station_id}:{local_id}"


def id_local(identifiant: str | int) -> int:
    """Accepte « sfax:12 » ou « 12 » et retourne 12."""
    texte = str(identifiant).strip()
    if ":" in texte:
        prefixe, _, suffixe = texte.partition(":")
        if prefixe.lower() != parametres.station_id.lower():
            raise RessourceIntrouvable(
                f"L'identifiant « {identifiant} » n'appartient pas à cette station.",
                {"station_attendue": parametres.station_id},
            )
        texte = suffixe
    if not texte.isdigit():
        raise RessourceIntrouvable(f"Identifiant de louage invalide : « {identifiant} ».")
    return int(texte)


# --------------------------------------------------------------------------- #
# Calculs de places
# --------------------------------------------------------------------------- #
def places_libres(ligne: sqlite3.Row | dict) -> int:
    return int(ligne["capacite"]) - (
        int(ligne["places_bloquees"])
        + int(ligne["places_reservees"])
        + int(ligne["places_occupees"])
    )


def quota_en_ligne_max(capacite: int) -> int:
    return int(math.floor(capacite * REGLES.quota_reservation_en_ligne))


def quota_en_ligne_restant(conn: sqlite3.Connection, louage_id: int, capacite: int) -> int:
    deja = repo.places_en_ligne_attribuees(conn, louage_id)
    return max(0, quota_en_ligne_max(capacite) - deja)


def etat_cible(ligne: sqlite3.Row | dict) -> EtatLouage:
    """État dérivé du remplissage, pour un louage en cours de remplissage."""
    etat = EtatLouage(ligne["etat"])
    if etat not in (
        EtatLouage.EN_REMPLISSAGE,
        EtatLouage.PRESQUE_COMPLET,
        EtatLouage.COMPLET,
        EtatLouage.PRET_A_PARTIR,
    ):
        return etat
    capacite = int(ligne["capacite"])
    occupees = int(ligne["places_occupees"])
    libres = places_libres(ligne)
    if occupees >= capacite:
        return EtatLouage.PRET_A_PARTIR
    if libres == 0:
        return EtatLouage.COMPLET
    if libres <= REGLES.seuil_presque_complet:
        return EtatLouage.PRESQUE_COMPLET
    return EtatLouage.EN_REMPLISSAGE


EVENEMENTS_ETAT = {
    EtatLouage.PRESQUE_COMPLET: TypeEvenement.LOUAGE_PRESQUE_COMPLET,
    EtatLouage.COMPLET: TypeEvenement.LOUAGE_COMPLET,
    EtatLouage.PRET_A_PARTIR: TypeEvenement.LOUAGE_PRET_AU_DEPART,
    EtatLouage.EN_TRAJET: TypeEvenement.LOUAGE_PARTI,
    EtatLouage.ARRIVE: TypeEvenement.LOUAGE_ARRIVE,
}


def appliquer_transition(
    conn: sqlite3.Connection,
    ligne: sqlite3.Row | dict,
    nouvel_etat: EtatLouage,
    motif: str,
    correlation_id: Optional[str] = None,
) -> None:
    """Applique une transition d'état en vérifiant qu'elle est autorisée."""
    etat_avant = str(ligne["etat"])
    if etat_avant == nouvel_etat.value:
        return
    if not transition_louage_autorisee(etat_avant, nouvel_etat.value):
        raise ConflitEtat(
            "TRANSITION_INTERDITE",
            f"Transition {etat_avant} -> {nouvel_etat.value} non autorisée.",
            {"etat_actuel": etat_avant, "etat_demande": nouvel_etat.value},
        )
    conn.execute("UPDATE louages SET etat = ? WHERE id = ?", (nouvel_etat.value, ligne["id"]))
    repo.journaliser_transition(conn, int(ligne["id"]), etat_avant, nouvel_etat.value, motif)
    type_evt = EVENEMENTS_ETAT.get(nouvel_etat)
    if type_evt:
        evenements.publier(
            conn,
            type_evt.value,
            {
                "louage_id": id_global(int(ligne["id"])),
                "destination": ligne["destination"],
                "etat": nouvel_etat.value,
                "etat_precedent": etat_avant,
                "places_libres": places_libres(ligne),
                "places_occupees": int(ligne["places_occupees"]),
                "capacite": int(ligne["capacite"]),
                "motif": motif,
            },
            correlation_id,
        )


def recalculer_etat(
    conn: sqlite3.Connection,
    louage_id: int,
    motif: str,
    correlation_id: Optional[str] = None,
) -> sqlite3.Row:
    """Relit le louage et ajuste son état d'après le remplissage courant."""
    ligne = repo.verrouiller_louage(conn, louage_id)
    if ligne is None:
        raise RessourceIntrouvable(f"Louage {id_global(louage_id)} introuvable.")
    cible = etat_cible(ligne)
    if cible.value != ligne["etat"]:
        appliquer_transition(conn, ligne, cible, motif, correlation_id)
        ligne = repo.verrouiller_louage(conn, louage_id)
    return ligne


def activer_file(conn: sqlite3.Connection, destination_id: int) -> Optional[int]:
    """Met le premier véhicule en attente en remplissage si la place est libre.

    L'ordre de passage de la file d'attente est strictement respecté : un seul
    louage est en remplissage par destination à la fois.
    """
    actif = conn.execute(
        """
        SELECT id FROM louages
        WHERE destination_id = ?
          AND etat IN ('EN_REMPLISSAGE','PRESQUE_COMPLET','COMPLET','PRET_A_PARTIR')
        LIMIT 1
        """,
        (destination_id,),
    ).fetchone()
    if actif is not None:
        return None
    suivant = repo.prochain_en_attente(conn, destination_id)
    if suivant is None:
        return None
    conn.execute(
        "UPDATE louages SET etat = ?, remplissage_debut_le = ? WHERE id = ?",
        (EtatLouage.EN_REMPLISSAGE.value, clock.iso(), suivant["id"]),
    )
    repo.journaliser_transition(
        conn, int(suivant["id"]), EtatLouage.EN_ATTENTE.value,
        EtatLouage.EN_REMPLISSAGE.value, "tete_de_file",
    )
    return int(suivant["id"])


# --------------------------------------------------------------------------- #
# Lecture / présentation
# --------------------------------------------------------------------------- #
def disponibilite_dict(ligne: sqlite3.Row, conn: Optional[sqlite3.Connection] = None) -> dict:
    from app.core.db import connexion

    conn = conn or connexion()
    capacite = int(ligne["capacite"])
    etat = EtatLouage(ligne["etat"])
    libres = places_libres(ligne)
    restant_en_ligne = quota_en_ligne_restant(conn, int(ligne["id"]), capacite)
    return {
        "louage_id": id_global(int(ligne["id"])),
        "places_capacite": capacite,
        "places_libres": libres,
        "places_bloquees": int(ligne["places_bloquees"]),
        "places_reservees": int(ligne["places_reservees"]),
        "places_occupees": int(ligne["places_occupees"]),
        "quota_en_ligne_restant": restant_en_ligne,
        "reservable": etat in ETATS_RESERVABLES and libres > 0 and restant_en_ligne > 0,
        "etat": etat.value,
    }


def louage_dict(ligne: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": id_global(int(ligne["id"])),
        "station_id": parametres.station_id,
        "vehicule_id": int(ligne["vehicule_id"]),
        "immatriculation": ligne["immatriculation"],
        "modele": ligne["modele"],
        "chauffeur_nom": ligne["chauffeur_nom"],
        "destination": ligne["destination"],
        "ville_depart": parametres.ville,
        "etat": ligne["etat"],
        "position_file": int(ligne["position_file"]),
        "tarif_dt": float(ligne["tarif_dt"]),
        "duree_minutes": int(ligne["duree_minutes"]),
        "disponibilite": disponibilite_dict(ligne),
        "cree_le": ligne["cree_le"],
        "remplissage_debut_le": ligne["remplissage_debut_le"],
        "depart_le": ligne["depart_le"],
        "arrivee_le": ligne["arrivee_le"],
    }


def obtenir_louage(identifiant: str | int) -> sqlite3.Row:
    ligne = repo.louage(id_local(identifiant))
    if ligne is None:
        raise RessourceIntrouvable(f"Louage « {identifiant} » introuvable.")
    return ligne


# --------------------------------------------------------------------------- #
# Opérations métier
# --------------------------------------------------------------------------- #
def creer_louage(vehicule_id: int, destination_id: int) -> dict:
    """Place un véhicule dans la file d'attente d'une destination."""
    vehicule = repo.vehicule_par_id(vehicule_id)
    if vehicule is None or not vehicule["actif"]:
        raise RessourceIntrouvable(f"Véhicule {vehicule_id} introuvable ou inactif.")
    destination = repo.destination_par_id(destination_id)
    if destination is None or not destination["actif"]:
        raise RessourceIntrouvable(f"Destination {destination_id} introuvable ou inactive.")
    with transaction() as conn:
        deja = conn.execute(
            """
            SELECT id FROM louages WHERE vehicule_id = ?
              AND etat NOT IN ('EN_TRAJET','ARRIVE','INDISPONIBLE')
            """,
            (vehicule_id,),
        ).fetchone()
        if deja is not None:
            raise ConflitEtat(
                "VEHICULE_DEJA_EN_FILE",
                f"Le véhicule {vehicule['immatriculation']} est déjà dans une file d'attente.",
                {"louage_id": id_global(int(deja["id"]))},
            )
        position = repo.position_file_max(conn, destination_id) + 1
        curseur = conn.execute(
            """
            INSERT INTO louages (vehicule_id, destination_id, etat, position_file,
                                 capacite, cree_le)
            VALUES (?,?,?,?,?,?)
            """,
            (vehicule_id, destination_id, EtatLouage.EN_ATTENTE.value, position,
             int(vehicule["capacite"]), clock.iso()),
        )
        louage_id = int(curseur.lastrowid)
        repo.journaliser_transition(conn, louage_id, None, EtatLouage.EN_ATTENTE.value,
                                    "mise_en_file")
        activer_file(conn, destination_id)
    return louage_dict(obtenir_louage(louage_id))


def enregistrer_passager_physique(
    identifiant: str | int, nom: str, nb_places: int = 1
) -> dict:
    """Enregistre un voyageur présent physiquement à la station (guichet).

    Les voyageurs physiques et les voyageurs en ligne consomment le même
    inventaire de places.
    """
    louage_id = id_local(identifiant)
    with transaction() as conn:
        ligne = repo.verrouiller_louage(conn, louage_id)
        if ligne is None:
            raise RessourceIntrouvable(f"Louage « {identifiant} » introuvable.")
        etat = EtatLouage(ligne["etat"])
        if etat not in ETATS_RESERVABLES:
            raise ConflitEtat(
                "LOUAGE_NON_RESERVABLE",
                f"Le louage est dans l'état {etat.value} : "
                "il n'accepte pas de nouveau passager.",
                {"etat": etat.value},
            )
        libres = places_libres(ligne)
        if nb_places > libres:
            raise ConflitEtat(
                "CAPACITE_DEPASSEE",
                f"{nb_places} place(s) demandée(s) pour {libres} place(s) libre(s).",
                {"places_libres": libres},
            )
        conn.execute(
            "UPDATE louages SET places_occupees = places_occupees + ? WHERE id = ?",
            (nb_places, louage_id),
        )
        curseur = conn.execute(
            """
            INSERT INTO passagers (louage_id, nom, nb_places, origine, enregistre_le)
            VALUES (?,?,?,'PHYSIQUE',?)
            """,
            (louage_id, nom.strip(), nb_places, clock.iso()),
        )
        passager_id = int(curseur.lastrowid)
        maintenant = clock.maintenant()
        conn.execute(
            """
            INSERT INTO arrivees_voyageurs
                (destination_id, nb_places, arrive_le, jour_semaine, creneau_heure, origine)
            VALUES (?,?,?,?,?,'REEL')
            """,
            (int(ligne["destination_id"]), nb_places, clock.iso(maintenant),
             clock.jour_semaine(maintenant), clock.creneau_horaire(maintenant)),
        )
        evenements.publier(
            conn,
            TypeEvenement.PASSAGER_ENREGISTRE.value,
            {
                "louage_id": id_global(louage_id),
                "destination": ligne["destination"],
                "nb_places": nb_places,
                "places_libres": places_libres(ligne) - nb_places,
            },
        )
        recalculer_etat(conn, louage_id, "enregistrement_passager_physique")
    return {
        "id": passager_id,
        "louage_id": id_global(louage_id),
        "nom": nom.strip(),
        "nb_places": nb_places,
        "origine": "PHYSIQUE",
        "enregistre_le": clock.iso(),
    }


def confirmer_depart(
    identifiant: str | int, force: bool = False, motif: Optional[str] = None
) -> dict:
    """Confirme le départ d'un louage (décision de l'agent de station).

    Départ normal : tous les passagers attribués sont physiquement présents.
    Départ forcé : l'agent décide de partir alors que des voyageurs attendus
    sont absents, à condition que le taux d'occupation minimal configuré soit
    atteint. Les réservations non honorées passent alors en EXPIREE et leurs
    places sont libérées (elles ne partent pas « avec » le véhicule).
    """
    louage_id = id_local(identifiant)
    with transaction() as conn:
        ligne = repo.verrouiller_louage(conn, louage_id)
        if ligne is None:
            raise RessourceIntrouvable(f"Louage « {identifiant} » introuvable.")
        etat = EtatLouage(ligne["etat"])
        if etat in (EtatLouage.EN_TRAJET, EtatLouage.ARRIVE):
            raise ConflitEtat(
                "LOUAGE_DEJA_PARTI",
                f"Le louage est déjà dans l'état {etat.value}.",
                {"etat": etat.value},
            )
        capacite = int(ligne["capacite"])
        occupees = int(ligne["places_occupees"])
        minimum = max(1, math.ceil(capacite * REGLES.occupation_min_depart_force))

        if etat is not EtatLouage.PRET_A_PARTIR:
            if not force:
                raise ConflitEtat(
                    "DEPART_IMPOSSIBLE",
                    "Le louage n'est pas prêt à partir : "
                    f"{occupees}/{capacite} passagers présents. "
                    "Utilisez un départ forcé si la règle métier le permet.",
                    {"places_occupees": occupees, "capacite": capacite,
                     "minimum_depart_force": minimum, "etat": etat.value},
                )
            if occupees < minimum:
                raise ConflitEtat(
                    "DEPART_IMPOSSIBLE",
                    f"Départ forcé refusé : {occupees} passagers présents, "
                    f"minimum requis {minimum}.",
                    {"places_occupees": occupees, "minimum_depart_force": minimum},
                )

        # Les réservations non honorées sont libérées avant le départ.
        liberees = []
        for reservation in conn.execute(
            """
            SELECT * FROM reservations WHERE louage_id = ?
              AND etat IN ('TEMPORAIRE','CONFIRMEE')
            """,
            (louage_id,),
        ).fetchall():
            colonne = (
                "places_bloquees"
                if reservation["etat"] == EtatReservation.TEMPORAIRE.value
                else "places_reservees"
            )
            conn.execute(
                f"UPDATE louages SET {colonne} = {colonne} - ? WHERE id = ?",
                (int(reservation["nb_places"]), louage_id),
            )
            conn.execute(
                "UPDATE reservations SET etat = ?, cloture_le = ?, motif = ? WHERE id = ?",
                (EtatReservation.EXPIREE.value, clock.iso(),
                 "voyageur absent au départ du véhicule", reservation["id"]),
            )
            evenements.publier(
                conn,
                TypeEvenement.RESERVATION_EXPIREE.value,
                {"code": reservation["code"], "louage_id": id_global(louage_id),
                 "motif": "absent_au_depart", "nb_places": int(reservation["nb_places"])},
                reservation["correlation_id"],
            )
            liberees.append(reservation["code"])

        # Les voyageurs présents consomment effectivement leur place.
        conn.execute(
            "UPDATE reservations SET etat = ?, cloture_le = ? "
            "WHERE louage_id = ? AND etat = ?",
            (EtatReservation.UTILISEE.value, clock.iso(), louage_id,
             EtatReservation.CHECK_IN_EFFECTUE.value),
        )

        ligne = repo.verrouiller_louage(conn, louage_id)
        depart_iso = clock.iso()
        maintenant = clock.maintenant()
        debut = clock.depuis_iso(ligne["remplissage_debut_le"])
        duree_remplissage = (
            round((maintenant - debut).total_seconds() / 60.0, 2) if debut else None
        )
        conn.execute(
            "UPDATE louages SET depart_le = ? WHERE id = ?", (depart_iso, louage_id)
        )
        ligne_maj = dict(ligne)
        ligne_maj["depart_le"] = depart_iso
        appliquer_transition(
            conn, ligne_maj, EtatLouage.EN_TRAJET,
            motif or ("depart_force" if force else "depart_normal"),
        )
        conn.execute(
            """
            INSERT INTO historique_departs
                (destination_id, vehicule_id, louage_id, depart_le,
                 duree_remplissage_minutes, nb_passagers, capacite,
                 jour_semaine, creneau_heure, origine)
            VALUES (?,?,?,?,?,?,?,?,?,'REEL')
            """,
            (int(ligne["destination_id"]), int(ligne["vehicule_id"]), louage_id,
             depart_iso, duree_remplissage, int(ligne["places_occupees"]),
             int(ligne["capacite"]), clock.jour_semaine(maintenant),
             clock.creneau_horaire(maintenant)),
        )
        # Le véhicule suivant peut commencer son remplissage.
        suivant = activer_file(conn, int(ligne["destination_id"]))

    resultat = louage_dict(obtenir_louage(louage_id))
    resultat["reservations_liberees"] = liberees
    resultat["louage_suivant"] = id_global(suivant) if suivant else None
    resultat["duree_remplissage_minutes"] = duree_remplissage
    return resultat


def confirmer_arrivee(identifiant: str | int, motif: Optional[str] = None) -> dict:
    louage_id = id_local(identifiant)
    with transaction() as conn:
        ligne = repo.verrouiller_louage(conn, louage_id)
        if ligne is None:
            raise RessourceIntrouvable(f"Louage « {identifiant} » introuvable.")
        if ligne["etat"] != EtatLouage.EN_TRAJET.value:
            raise ConflitEtat(
                "TRANSITION_INTERDITE",
                f"Seul un louage EN_TRAJET peut arriver (état actuel : {ligne['etat']}).",
                {"etat": ligne["etat"]},
            )
        arrivee_iso = clock.iso()
        conn.execute(
            "UPDATE louages SET arrivee_le = ? WHERE id = ?", (arrivee_iso, louage_id)
        )
        conn.execute(
            "UPDATE historique_departs SET arrivee_le = ? WHERE louage_id = ?",
            (arrivee_iso, louage_id),
        )
        ligne_maj = dict(ligne)
        ligne_maj["arrivee_le"] = arrivee_iso
        appliquer_transition(conn, ligne_maj, EtatLouage.ARRIVE, motif or "arrivee_confirmee")
    return louage_dict(obtenir_louage(louage_id))


def declarer_indisponible(identifiant: str | int, motif: str) -> dict:
    louage_id = id_local(identifiant)
    with transaction() as conn:
        ligne = repo.verrouiller_louage(conn, louage_id)
        if ligne is None:
            raise RessourceIntrouvable(f"Louage « {identifiant} » introuvable.")
        for reservation in conn.execute(
            "SELECT * FROM reservations WHERE louage_id = ? AND etat IN "
            "('TEMPORAIRE','CONFIRMEE','CHECK_IN_EFFECTUE')",
            (louage_id,),
        ).fetchall():
            conn.execute(
                "UPDATE reservations SET etat = ?, cloture_le = ?, motif = ? WHERE id = ?",
                (EtatReservation.ANNULEE.value, clock.iso(),
                 f"véhicule indisponible : {motif}", reservation["id"]),
            )
            evenements.publier(
                conn, TypeEvenement.RESERVATION_ANNULEE.value,
                {"code": reservation["code"], "louage_id": id_global(louage_id),
                 "motif": "vehicule_indisponible"}, reservation["correlation_id"],
            )
        conn.execute(
            "UPDATE louages SET places_bloquees = 0, places_reservees = 0, "
            "places_occupees = 0 WHERE id = ?",
            (louage_id,),
        )
        appliquer_transition(conn, ligne, EtatLouage.INDISPONIBLE, motif)
        activer_file(conn, int(ligne["destination_id"]))
    return louage_dict(obtenir_louage(louage_id))
