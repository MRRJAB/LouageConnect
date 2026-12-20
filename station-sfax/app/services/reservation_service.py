# -*- coding: utf-8 -*-
"""Cycle de vie des réservations de la station de Sfax.

TEMPORAIRE -> CONFIRMEE -> CHECK_IN_EFFECTUE -> UTILISEE
     |             |                |
     +-> ANNULEE / EXPIREE <--------+

Toutes les opérations sensibles sont idempotentes : rejouer `confirmer`,
`annuler` ou une création portant la même clé d'idempotence ne produit jamais
de double effet. C'est indispensable au pattern Saga de LouageConnect, qui
peut relancer une étape dont la réponse a été perdue.
"""
from __future__ import annotations

import sqlite3
from typing import Any, Optional

from app.core import clock
from app.core.config import parametres
from app.core.db import transaction
from app.core.errors import ConflitEtat, RequeteInvalide, RessourceIntrouvable
from app.core.security import nouveau_code_reservation
from app.models.enums import (
    ETATS_RESERVABLES,
    EtatLouage,
    EtatReservation,
    SourceReservation,
    TypeEvenement,
)
from app.repositories import station_repo as repo
from app.services import evenements, louage_service

REGLES = parametres.regles


def reservation_dict(ligne: sqlite3.Row) -> dict[str, Any]:
    return {
        "code": ligne["code"],
        "station_id": parametres.station_id,
        "louage_id": louage_service.id_global(int(ligne["louage_id"])),
        "destination": ligne["destination"],
        "ville_depart": parametres.ville,
        "nom_passager": ligne["nom_passager"],
        "nb_places": int(ligne["nb_places"]),
        "etat": ligne["etat"],
        "source": ligne["source"],
        "tarif_total_dt": round(float(ligne["tarif_dt"]) * int(ligne["nb_places"]), 3),
        "cree_le": ligne["cree_le"],
        "expire_le": ligne["expire_le"],
        "confirme_le": ligne["confirme_le"],
        "checkin_le": ligne["checkin_le"],
        "cloture_le": ligne["cloture_le"],
        "motif": ligne["motif"],
        "correlation_id": ligne["correlation_id"],
    }


def obtenir(code: str) -> dict[str, Any]:
    ligne = repo.reservation_par_code(code)
    if ligne is None:
        raise RessourceIntrouvable(f"Réservation « {code} » introuvable.")
    return reservation_dict(ligne)


# --------------------------------------------------------------------------- #
# Création (blocage temporaire d'une place)
# --------------------------------------------------------------------------- #
def creer(
    louage_identifiant: str | int,
    nom_passager: str,
    nb_places: int = 1,
    telephone: Optional[str] = None,
    source: str = SourceReservation.EN_LIGNE.value,
    correlation_id: Optional[str] = None,
    cle_idempotence: Optional[str] = None,
) -> tuple[dict[str, Any], bool]:
    """Bloque temporairement des places. Retourne (réservation, deja_existante)."""
    if nb_places > REGLES.places_max_par_reservation:
        raise RequeteInvalide(
            f"Maximum {REGLES.places_max_par_reservation} places par réservation.",
            {"nb_places_max": REGLES.places_max_par_reservation},
        )
    if cle_idempotence:
        existante = repo.reservation_par_cle_idempotence(cle_idempotence)
        if existante is not None:
            return reservation_dict(existante), True

    louage_id = louage_service.id_local(louage_identifiant)

    with transaction() as conn:
        # Deuxième vérification d'idempotence à l'intérieur du verrou :
        # deux requêtes identiques simultanées ne créent qu'une réservation.
        if cle_idempotence:
            deja = conn.execute(
                "SELECT code FROM reservations WHERE cle_idempotence = ?",
                (cle_idempotence,),
            ).fetchone()
            if deja is not None:
                return obtenir(deja["code"]), True

        ligne = repo.verrouiller_louage(conn, louage_id)
        if ligne is None:
            raise RessourceIntrouvable(f"Louage « {louage_identifiant} » introuvable.")
        etat = EtatLouage(ligne["etat"])
        if etat in (EtatLouage.EN_TRAJET, EtatLouage.ARRIVE):
            raise ConflitEtat(
                "LOUAGE_DEJA_PARTI",
                f"Le louage est déjà parti (état {etat.value}).", {"etat": etat.value},
            )
        if etat not in ETATS_RESERVABLES:
            raise ConflitEtat(
                "LOUAGE_NON_RESERVABLE",
                f"Le louage est dans l'état {etat.value} et n'accepte pas de réservation.",
                {"etat": etat.value},
            )
        libres = louage_service.places_libres(ligne)
        if nb_places > libres:
            raise ConflitEtat(
                "CAPACITE_DEPASSEE",
                f"{nb_places} place(s) demandée(s) pour {libres} place(s) libre(s).",
                {"places_libres": libres, "places_demandees": nb_places},
            )
        if source == SourceReservation.EN_LIGNE.value:
            restant = louage_service.quota_en_ligne_restant(
                conn, louage_id, int(ligne["capacite"])
            )
            if nb_places > restant:
                raise ConflitEtat(
                    "QUOTA_EN_LIGNE_ATTEINT",
                    f"Quota de réservation en ligne atteint : {restant} place(s) "
                    f"encore réservable(s) en ligne sur ce louage.",
                    {"quota_restant": restant,
                     "quota_total": louage_service.quota_en_ligne_max(int(ligne["capacite"]))},
                )

        code = nouveau_code_reservation()
        while conn.execute(
            "SELECT 1 FROM reservations WHERE code = ?", (code,)
        ).fetchone():
            code = nouveau_code_reservation()

        conn.execute(
            "UPDATE louages SET places_bloquees = places_bloquees + ? WHERE id = ?",
            (nb_places, louage_id),
        )
        expire_le = clock.iso(clock.dans(REGLES.duree_blocage_secondes))
        conn.execute(
            """
            INSERT INTO reservations
                (code, louage_id, nom_passager, telephone, nb_places, etat, source,
                 cle_idempotence, correlation_id, cree_le, expire_le)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """,
            (code, louage_id, nom_passager.strip(), telephone, nb_places,
             EtatReservation.TEMPORAIRE.value, source, cle_idempotence,
             correlation_id, clock.iso(), expire_le),
        )
        evenements.publier(
            conn,
            TypeEvenement.RESERVATION_CREEE.value,
            {
                "code": code,
                "louage_id": louage_service.id_global(louage_id),
                "destination": ligne["destination"],
                "nb_places": nb_places,
                "etat": EtatReservation.TEMPORAIRE.value,
                "expire_le": expire_le,
            },
            correlation_id,
        )
        louage_service.recalculer_etat(conn, louage_id, "blocage_place", correlation_id)

    return obtenir(code), False


# --------------------------------------------------------------------------- #
# Confirmation
# --------------------------------------------------------------------------- #
def confirmer(code: str) -> dict[str, Any]:
    with transaction() as conn:
        ligne = conn.execute(
            "SELECT * FROM reservations WHERE code = ?", (code.strip().upper(),)
        ).fetchone()
        if ligne is None:
            raise RessourceIntrouvable(f"Réservation « {code} » introuvable.")
        etat = EtatReservation(ligne["etat"])
        # Idempotence : déjà confirmée (ou au-delà) => succès sans effet.
        if etat in (
            EtatReservation.CONFIRMEE,
            EtatReservation.CHECK_IN_EFFECTUE,
            EtatReservation.UTILISEE,
        ):
            return obtenir(code)
        if etat is EtatReservation.EXPIREE:
            raise ConflitEtat(
                "RESERVATION_EXPIREE",
                "La réservation a expiré : la place a été libérée.",
                {"etat": etat.value, "expire_le": ligne["expire_le"]},
            )
        if etat is EtatReservation.ANNULEE:
            raise ConflitEtat(
                "RESERVATION_ANNULEE", "La réservation est annulée.", {"etat": etat.value}
            )
        if clock.est_depasse(ligne["expire_le"]):
            _expirer(conn, ligne)
            raise ConflitEtat(
                "RESERVATION_EXPIREE",
                "Le délai de confirmation est dépassé : la place a été libérée.",
                {"expire_le": ligne["expire_le"]},
            )

        louage_id = int(ligne["louage_id"])
        louage = repo.verrouiller_louage(conn, louage_id)
        if louage is None:
            raise RessourceIntrouvable("Louage de la réservation introuvable.")
        if louage["etat"] in (EtatLouage.EN_TRAJET.value, EtatLouage.ARRIVE.value):
            raise ConflitEtat(
                "LOUAGE_DEJA_PARTI",
                "Le louage est déjà parti : la réservation ne peut plus être confirmée.",
                {"etat": louage["etat"]},
            )
        nb = int(ligne["nb_places"])
        conn.execute(
            "UPDATE louages SET places_bloquees = places_bloquees - ?, "
            "places_reservees = places_reservees + ? WHERE id = ?",
            (nb, nb, louage_id),
        )
        expire_le = clock.iso(clock.dans(REGLES.delai_presentation_secondes))
        conn.execute(
            "UPDATE reservations SET etat = ?, confirme_le = ?, expire_le = ? WHERE id = ?",
            (EtatReservation.CONFIRMEE.value, clock.iso(), expire_le, ligne["id"]),
        )
        evenements.publier(
            conn,
            TypeEvenement.RESERVATION_CONFIRMEE.value,
            {
                "code": ligne["code"],
                "louage_id": louage_service.id_global(louage_id),
                "destination": louage["destination"],
                "nb_places": nb,
                "delai_presentation_le": expire_le,
            },
            ligne["correlation_id"],
        )
        louage_service.recalculer_etat(
            conn, louage_id, "confirmation_reservation", ligne["correlation_id"]
        )
    return obtenir(code)


# --------------------------------------------------------------------------- #
# Check-in du voyageur présent à la station
# --------------------------------------------------------------------------- #
def check_in(code: str) -> dict[str, Any]:
    with transaction() as conn:
        ligne = conn.execute(
            "SELECT * FROM reservations WHERE code = ?", (code.strip().upper(),)
        ).fetchone()
        if ligne is None:
            raise RessourceIntrouvable(f"Réservation « {code} » introuvable.")
        etat = EtatReservation(ligne["etat"])
        if etat in (EtatReservation.CHECK_IN_EFFECTUE, EtatReservation.UTILISEE):
            return obtenir(code)
        if etat is EtatReservation.TEMPORAIRE:
            raise ConflitEtat(
                "RESERVATION_NON_CONFIRMEE",
                "La réservation doit être confirmée avant le check-in.",
                {"etat": etat.value},
            )
        if etat in (EtatReservation.ANNULEE, EtatReservation.EXPIREE):
            raise ConflitEtat(
                f"RESERVATION_{etat.value}",
                f"Réservation {etat.value.lower()} : check-in impossible.",
                {"etat": etat.value},
            )
        if clock.est_depasse(ligne["expire_le"]):
            _expirer(conn, ligne)
            raise ConflitEtat(
                "RESERVATION_EXPIREE",
                "Le délai de présentation est dépassé : la place a été libérée.",
                {"expire_le": ligne["expire_le"]},
            )

        louage_id = int(ligne["louage_id"])
        louage = repo.verrouiller_louage(conn, louage_id)
        if louage is None:
            raise RessourceIntrouvable("Louage de la réservation introuvable.")
        if louage["etat"] in (EtatLouage.EN_TRAJET.value, EtatLouage.ARRIVE.value):
            raise ConflitEtat(
                "LOUAGE_DEJA_PARTI", "Le louage est déjà parti.", {"etat": louage["etat"]}
            )
        nb = int(ligne["nb_places"])
        conn.execute(
            "UPDATE louages SET places_reservees = places_reservees - ?, "
            "places_occupees = places_occupees + ? WHERE id = ?",
            (nb, nb, louage_id),
        )
        conn.execute(
            "UPDATE reservations SET etat = ?, checkin_le = ?, expire_le = NULL WHERE id = ?",
            (EtatReservation.CHECK_IN_EFFECTUE.value, clock.iso(), ligne["id"]),
        )
        conn.execute(
            """
            INSERT INTO passagers (louage_id, nom, nb_places, origine,
                                   reservation_id, enregistre_le)
            VALUES (?,?,?,'RESERVATION',?,?)
            """,
            (louage_id, ligne["nom_passager"], nb, ligne["id"], clock.iso()),
        )
        maintenant = clock.maintenant()
        conn.execute(
            """
            INSERT INTO arrivees_voyageurs
                (destination_id, nb_places, arrive_le, jour_semaine, creneau_heure, origine)
            VALUES (?,?,?,?,?,'REEL')
            """,
            (int(louage["destination_id"]), nb, clock.iso(maintenant),
             clock.jour_semaine(maintenant), clock.creneau_horaire(maintenant)),
        )
        evenements.publier(
            conn,
            TypeEvenement.CHECK_IN_EFFECTUE.value,
            {
                "code": ligne["code"],
                "louage_id": louage_service.id_global(louage_id),
                "destination": louage["destination"],
                "nb_places": nb,
            },
            ligne["correlation_id"],
        )
        louage_service.recalculer_etat(conn, louage_id, "check_in", ligne["correlation_id"])
    return obtenir(code)


# --------------------------------------------------------------------------- #
# Annulation (transaction compensatoire du Saga)
# --------------------------------------------------------------------------- #
def annuler(code: str, motif: Optional[str] = None) -> dict[str, Any]:
    with transaction() as conn:
        ligne = conn.execute(
            "SELECT * FROM reservations WHERE code = ?", (code.strip().upper(),)
        ).fetchone()
        if ligne is None:
            raise RessourceIntrouvable(f"Réservation « {code} » introuvable.")
        etat = EtatReservation(ligne["etat"])
        # Idempotence : une annulation rejouée est un succès silencieux.
        if etat in (EtatReservation.ANNULEE, EtatReservation.EXPIREE):
            return obtenir(code)
        if etat is EtatReservation.UTILISEE:
            raise ConflitEtat(
                "RESERVATION_UTILISEE",
                "La réservation a déjà été utilisée : annulation impossible.",
                {"etat": etat.value},
            )
        louage_id = int(ligne["louage_id"])
        nb = int(ligne["nb_places"])
        colonne = {
            EtatReservation.TEMPORAIRE: "places_bloquees",
            EtatReservation.CONFIRMEE: "places_reservees",
            EtatReservation.CHECK_IN_EFFECTUE: "places_occupees",
        }[etat]
        conn.execute(
            f"UPDATE louages SET {colonne} = MAX(0, {colonne} - ?) WHERE id = ?",
            (nb, louage_id),
        )
        if etat is EtatReservation.CHECK_IN_EFFECTUE:
            conn.execute("DELETE FROM passagers WHERE reservation_id = ?", (ligne["id"],))
        conn.execute(
            "UPDATE reservations SET etat = ?, cloture_le = ?, motif = ?, "
            "expire_le = NULL WHERE id = ?",
            (EtatReservation.ANNULEE.value, clock.iso(),
             motif or "annulation demandée", ligne["id"]),
        )
        evenements.publier(
            conn,
            TypeEvenement.RESERVATION_ANNULEE.value,
            {
                "code": ligne["code"],
                "louage_id": louage_service.id_global(louage_id),
                "nb_places": nb,
                "etat_precedent": etat.value,
                "motif": motif or "annulation demandée",
            },
            ligne["correlation_id"],
        )
        louage_service.recalculer_etat(
            conn, louage_id, "annulation_reservation", ligne["correlation_id"]
        )
    return obtenir(code)


# --------------------------------------------------------------------------- #
# Expiration automatique
# --------------------------------------------------------------------------- #
def _expirer(conn: sqlite3.Connection, ligne: sqlite3.Row) -> None:
    etat = EtatReservation(ligne["etat"])
    colonne = (
        "places_bloquees" if etat is EtatReservation.TEMPORAIRE else "places_reservees"
    )
    louage_id = int(ligne["louage_id"])
    conn.execute(
        f"UPDATE louages SET {colonne} = MAX(0, {colonne} - ?) WHERE id = ?",
        (int(ligne["nb_places"]), louage_id),
    )
    motif = (
        "délai de confirmation dépassé"
        if etat is EtatReservation.TEMPORAIRE
        else "voyageur non présenté dans le délai"
    )
    conn.execute(
        "UPDATE reservations SET etat = ?, cloture_le = ?, motif = ?, "
        "expire_le = expire_le WHERE id = ?",
        (EtatReservation.EXPIREE.value, clock.iso(), motif, ligne["id"]),
    )
    evenements.publier(
        conn,
        TypeEvenement.RESERVATION_EXPIREE.value,
        {
            "code": ligne["code"],
            "louage_id": louage_service.id_global(louage_id),
            "nb_places": int(ligne["nb_places"]),
            "etat_precedent": etat.value,
            "motif": motif,
        },
        ligne["correlation_id"],
    )
    louage_service.recalculer_etat(conn, louage_id, "expiration_reservation")


def balayer_expirations() -> list[str]:
    """Libère les places des réservations dont le délai est dépassé."""
    expirees: list[str] = []
    with transaction() as conn:
        for ligne in repo.reservations_a_expirer(conn, clock.iso()):
            _expirer(conn, ligne)
            expirees.append(ligne["code"])
    return expirees
