# -*- coding: utf-8 -*-
"""Cycles de vie du domaine et règles de transition explicites.

Ces machines à états sont identiques (conceptuellement) à celles de la
station de Gafsa ; chaque station en possède sa propre implémentation, il n'y
a aucune dépendance de code entre les deux.
"""
from __future__ import annotations

from enum import Enum


class EtatLouage(str, Enum):
    EN_ATTENTE = "EN_ATTENTE"            # dans la file, pas encore en remplissage
    EN_REMPLISSAGE = "EN_REMPLISSAGE"    # en tête de file, accepte des places
    PRESQUE_COMPLET = "PRESQUE_COMPLET"  # places libres <= seuil, > 0
    COMPLET = "COMPLET"                  # 0 place libre (places attribuées)
    PRET_A_PARTIR = "PRET_A_PARTIR"      # tous les passagers sont physiquement présents
    EN_TRAJET = "EN_TRAJET"
    ARRIVE = "ARRIVE"
    INDISPONIBLE = "INDISPONIBLE"


class EtatReservation(str, Enum):
    TEMPORAIRE = "TEMPORAIRE"                # place bloquée, en attente de confirmation
    CONFIRMEE = "CONFIRMEE"                  # place réservée, voyageur attendu
    CHECK_IN_EFFECTUE = "CHECK_IN_EFFECTUE"  # voyageur présent à la station
    UTILISEE = "UTILISEE"                    # le louage est parti avec le voyageur
    ANNULEE = "ANNULEE"
    EXPIREE = "EXPIREE"


class SourceReservation(str, Enum):
    EN_LIGNE = "EN_LIGNE"
    GUICHET = "GUICHET"


# États dans lesquels un louage peut recevoir de nouvelles réservations.
ETATS_RESERVABLES = {
    EtatLouage.EN_REMPLISSAGE,
    EtatLouage.PRESQUE_COMPLET,
}

# États terminaux (plus aucune opération de réservation possible).
ETATS_TERMINES = {EtatLouage.EN_TRAJET, EtatLouage.ARRIVE, EtatLouage.INDISPONIBLE}

# Transitions autorisées du cycle de vie d'un louage.
TRANSITIONS_LOUAGE: dict[EtatLouage, set[EtatLouage]] = {
    EtatLouage.EN_ATTENTE: {EtatLouage.EN_REMPLISSAGE, EtatLouage.INDISPONIBLE},
    EtatLouage.EN_REMPLISSAGE: {
        EtatLouage.PRESQUE_COMPLET,
        EtatLouage.COMPLET,
        EtatLouage.PRET_A_PARTIR,
        EtatLouage.EN_TRAJET,       # départ forcé par l'agent (règle métier)
        EtatLouage.INDISPONIBLE,
    },
    EtatLouage.PRESQUE_COMPLET: {
        EtatLouage.EN_REMPLISSAGE,  # retour arrière après annulation/expiration
        EtatLouage.COMPLET,
        EtatLouage.PRET_A_PARTIR,
        EtatLouage.EN_TRAJET,
        EtatLouage.INDISPONIBLE,
    },
    EtatLouage.COMPLET: {
        EtatLouage.PRESQUE_COMPLET,
        EtatLouage.EN_REMPLISSAGE,
        EtatLouage.PRET_A_PARTIR,
        EtatLouage.EN_TRAJET,
        EtatLouage.INDISPONIBLE,
    },
    EtatLouage.PRET_A_PARTIR: {
        EtatLouage.EN_TRAJET,
        EtatLouage.COMPLET,
        EtatLouage.PRESQUE_COMPLET,
        EtatLouage.INDISPONIBLE,
    },
    EtatLouage.EN_TRAJET: {EtatLouage.ARRIVE},
    EtatLouage.ARRIVE: set(),
    EtatLouage.INDISPONIBLE: {EtatLouage.EN_ATTENTE},
}

# Transitions autorisées du cycle de vie d'une réservation.
TRANSITIONS_RESERVATION: dict[EtatReservation, set[EtatReservation]] = {
    EtatReservation.TEMPORAIRE: {
        EtatReservation.CONFIRMEE,
        EtatReservation.ANNULEE,
        EtatReservation.EXPIREE,
    },
    EtatReservation.CONFIRMEE: {
        EtatReservation.CHECK_IN_EFFECTUE,
        EtatReservation.ANNULEE,
        EtatReservation.EXPIREE,
    },
    EtatReservation.CHECK_IN_EFFECTUE: {EtatReservation.UTILISEE, EtatReservation.ANNULEE},
    EtatReservation.UTILISEE: set(),
    EtatReservation.ANNULEE: set(),
    EtatReservation.EXPIREE: set(),
}


def transition_louage_autorisee(avant: str, apres: str) -> bool:
    try:
        return EtatLouage(apres) in TRANSITIONS_LOUAGE[EtatLouage(avant)]
    except (KeyError, ValueError):
        return False


def transition_reservation_autorisee(avant: str, apres: str) -> bool:
    try:
        return EtatReservation(apres) in TRANSITIONS_RESERVATION[EtatReservation(avant)]
    except (KeyError, ValueError):
        return False


class TypeEvenement(str, Enum):
    RESERVATION_CREEE = "ReservationCreee"
    RESERVATION_CONFIRMEE = "ReservationConfirmee"
    RESERVATION_ANNULEE = "ReservationAnnulee"
    RESERVATION_EXPIREE = "ReservationExpiree"
    PASSAGER_ENREGISTRE = "PassagerEnregistre"
    CHECK_IN_EFFECTUE = "CheckInEffectue"
    LOUAGE_PRESQUE_COMPLET = "LouagePresqueComplet"
    LOUAGE_COMPLET = "LouageComplet"
    LOUAGE_PRET_AU_DEPART = "LouagePretAuDepart"
    LOUAGE_PARTI = "LouageParti"
    LOUAGE_ARRIVE = "LouageArrive"
