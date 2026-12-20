# -*- coding: utf-8 -*-
"""Estimation statistique du temps d'attente et statistiques de fréquentation.

Méthode (déterministe, explicable, sans apprentissage automatique) :

    places manquantes = capacité - passagers physiquement présents
    besoin physique   = places manquantes - places réservées confirmées
                        (les voyageurs ayant réservé sont attendus)
    temps estimé      = besoin physique / taux moyen d'arrivée

Le taux moyen d'arrivée provient de l'historique réel des arrivées de
voyageurs de la station, pour la même destination et le même créneau horaire.
L'intervalle affiché provient de l'écart-type observé des arrivées par
journée. Lorsque les observations sont insuffisantes ou que le taux est nul,
aucune estimation n'est produite : le champ reste `null` et la qualité est
explicitement signalée.
"""
from __future__ import annotations

import sqlite3
import statistics
from collections import defaultdict
from typing import Any, Optional

from app.core import clock
from app.core.config import parametres
from app.core.db import lire_tous, lire_un
from app.core.errors import RessourceIntrouvable
from app.models.enums import EtatLouage
from app.repositories import station_repo as repo
from app.services import louage_service

OBSERVATIONS_SUFFISANTES = 5
OBSERVATIONS_MINIMALES = 2
QUALITE_SUFFISANTE = "SUFFISANTE"
QUALITE_FAIBLE = "FAIBLE"
QUALITE_INSUFFISANTE = "INSUFFISANTE"


def _arrivees_par_journee(
    destination_id: int, creneau: Optional[int], jour: Optional[int]
) -> dict[str, int]:
    """Nombre de places arrivées, regroupées par journée calendaire."""
    sql = "SELECT arrive_le, nb_places FROM arrivees_voyageurs WHERE destination_id = ?"
    params: list[Any] = [destination_id]
    if creneau is not None:
        sql += " AND creneau_heure = ?"
        params.append(creneau)
    if jour is not None:
        sql += " AND jour_semaine = ?"
        params.append(jour)
    par_jour: dict[str, int] = defaultdict(int)
    for ligne in lire_tous(sql, params):
        journee = str(ligne["arrive_le"])[:10]
        par_jour[journee] += int(ligne["nb_places"])
    return dict(par_jour)


def taux_arrivee(destination_id: int, creneau: Optional[int] = None) -> dict[str, Any]:
    """Taux moyen d'arrivée de voyageurs (places par heure) et variabilité."""
    maintenant = clock.maintenant()
    creneau = clock.creneau_horaire(maintenant) if creneau is None else creneau
    jour = clock.jour_semaine(maintenant)

    tentatives = [
        ("destination + créneau horaire + jour de la semaine", creneau, jour),
        ("destination + créneau horaire", creneau, None),
        ("destination, tous créneaux confondus", None, None),
    ]
    for methode, c, j in tentatives:
        par_jour = _arrivees_par_journee(destination_id, c, j)
        if len(par_jour) >= OBSERVATIONS_MINIMALES:
            valeurs = list(par_jour.values())
            # Chaque journée observée représente une heure d'observation
            # lorsqu'un créneau est fixé, sinon 24 heures.
            heures_par_observation = 1.0 if c is not None else 24.0
            moyenne = statistics.fmean(valeurs) / heures_par_observation
            ecart = (
                statistics.stdev(valeurs) / heures_par_observation
                if len(valeurs) > 1
                else 0.0
            )
            return {
                "taux_par_heure": round(moyenne, 3),
                "ecart_type_par_heure": round(ecart, 3),
                "observations": len(valeurs),
                "methode": methode,
                "creneau": c,
            }
    return {
        "taux_par_heure": 0.0,
        "ecart_type_par_heure": 0.0,
        "observations": len(_arrivees_par_journee(destination_id, None, None)),
        "methode": "historique insuffisant",
        "creneau": creneau,
    }


def estimer_attente(identifiant: str | int) -> dict[str, Any]:
    ligne = louage_service.obtenir_louage(identifiant)
    capacite = int(ligne["capacite"])
    occupees = int(ligne["places_occupees"])
    reservees = int(ligne["places_reservees"])
    bloquees = int(ligne["places_bloquees"])
    etat = EtatLouage(ligne["etat"])
    base = {
        "louage_id": louage_service.id_global(int(ligne["id"])),
        "destination": ligne["destination"],
        "places_manquantes": max(0, capacite - occupees),
    }

    if etat in (EtatLouage.EN_TRAJET, EtatLouage.ARRIVE, EtatLouage.INDISPONIBLE):
        return {
            **base, "taux_arrivee_par_heure": None, "minutes_estimees": None,
            "minutes_min": None, "minutes_max": None,
            "qualite": QUALITE_INSUFFISANTE, "methode": "sans objet",
            "observations": 0,
            "explication": f"Le louage est dans l'état {etat.value} : "
                           "aucune estimation d'attente n'est pertinente.",
        }

    if etat is EtatLouage.PRET_A_PARTIR or occupees >= capacite:
        return {
            **base, "taux_arrivee_par_heure": None, "minutes_estimees": 0.0,
            "minutes_min": 0.0, "minutes_max": 0.0,
            "qualite": QUALITE_SUFFISANTE, "methode": "véhicule complet et embarqué",
            "observations": 0,
            "explication": "Tous les passagers sont présents : "
                           "le départ est à la main de l'agent de station.",
        }

    besoin_physique = max(0, capacite - occupees - reservees - bloquees)
    stats = taux_arrivee(int(ligne["destination_id"]))
    taux_h = float(stats["taux_par_heure"])
    ecart_h = float(stats["ecart_type_par_heure"])
    observations = int(stats["observations"])

    if besoin_physique == 0:
        # Toutes les places restantes sont déjà attribuées à des voyageurs
        # attendus : l'attente dépend de leur présentation, pas des arrivées.
        attendus = reservees + bloquees
        delai_max = round(parametres.regles.delai_presentation_secondes / 60.0, 1)
        return {
            **base, "taux_arrivee_par_heure": taux_h or None,
            "minutes_estimees": None, "minutes_min": 0.0, "minutes_max": delai_max,
            "qualite": QUALITE_FAIBLE,
            "methode": "attente bornée par le délai de présentation",
            "observations": observations,
            "explication": f"{attendus} place(s) sont déjà attribuées à des voyageurs "
                           f"attendus. Le départ dépend de leur présentation "
                           f"(délai maximal {delai_max} min), pas de nouvelles arrivées : "
                           "aucune durée moyenne n'est publiée.",
        }

    if taux_h <= 0 or observations < OBSERVATIONS_MINIMALES:
        return {
            **base, "taux_arrivee_par_heure": taux_h or None,
            "minutes_estimees": None, "minutes_min": None, "minutes_max": None,
            "qualite": QUALITE_INSUFFISANTE, "methode": stats["methode"],
            "observations": observations,
            "explication": "Historique d'arrivées insuffisant pour cette destination "
                           f"({observations} journée(s) observée(s), taux mesuré "
                           f"{taux_h}/h) : aucune estimation n'est publiée.",
        }

    taux_min = max(0.0, taux_h - ecart_h)
    taux_max = taux_h + ecart_h
    minutes = besoin_physique / taux_h * 60.0
    minutes_min = besoin_physique / taux_max * 60.0 if taux_max > 0 else None
    minutes_max = besoin_physique / taux_min * 60.0 if taux_min > 0 else None
    qualite = (
        QUALITE_SUFFISANTE if observations >= OBSERVATIONS_SUFFISANTES else QUALITE_FAIBLE
    )
    return {
        **base,
        "taux_arrivee_par_heure": round(taux_h, 2),
        "minutes_estimees": round(minutes, 1),
        "minutes_min": round(minutes_min, 1) if minutes_min is not None else None,
        "minutes_max": round(minutes_max, 1) if minutes_max is not None else None,
        "qualite": qualite,
        "methode": f"places manquantes / taux d'arrivée ({stats['methode']})",
        "observations": observations,
        "explication": (
            f"Il manque {besoin_physique} voyageur(s) non encore attribué(s). "
            f"Le taux d'arrivée mesuré est de {round(taux_h, 2)} voyageur(s)/heure "
            f"(écart-type {round(ecart_h, 2)}), soit une attente estimée de "
            f"{round(minutes, 1)} min. "
            f"{reservees + bloquees} place(s) sont par ailleurs attribuées à des "
            "voyageurs attendus."
        ),
    }


# --------------------------------------------------------------------------- #
# Statistiques de fréquentation (espace agent)
# --------------------------------------------------------------------------- #
def statistiques_frequentation(limite_jours: int = 30) -> dict[str, Any]:
    par_destination = lire_tous(
        """
        SELECT d.ville AS destination,
               COUNT(*)                            AS departs,
               AVG(h.nb_passagers * 1.0 / h.capacite) AS taux_occupation,
               AVG(h.duree_remplissage_minutes)    AS remplissage_moyen,
               SUM(h.nb_passagers)                 AS voyageurs
        FROM historique_departs h
        JOIN destinations d ON d.id = h.destination_id
        GROUP BY d.ville ORDER BY departs DESC
        """
    )
    par_creneau = lire_tous(
        """
        SELECT creneau_heure, COUNT(*) AS departs, SUM(nb_passagers) AS voyageurs
        FROM historique_departs GROUP BY creneau_heure ORDER BY creneau_heure
        """
    )
    reservations = lire_tous(
        "SELECT etat, COUNT(*) AS n FROM reservations GROUP BY etat"
    )
    total = lire_un(
        """
        SELECT COUNT(*) AS departs, COALESCE(SUM(nb_passagers),0) AS voyageurs,
               AVG(nb_passagers * 1.0 / capacite) AS taux_occupation,
               AVG(duree_remplissage_minutes) AS remplissage_moyen
        FROM historique_departs
        """
    )
    return {
        "station_id": parametres.station_id,
        "genere_le": clock.iso(),
        "total": {
            "departs": int(total["departs"] or 0),
            "voyageurs": int(total["voyageurs"] or 0),
            "taux_occupation_moyen": round(float(total["taux_occupation"] or 0), 3),
            "duree_remplissage_moyenne_minutes": (
                round(float(total["remplissage_moyen"]), 1)
                if total["remplissage_moyen"] is not None else None
            ),
        },
        "par_destination": [
            {
                "destination": l["destination"],
                "departs": int(l["departs"]),
                "voyageurs": int(l["voyageurs"] or 0),
                "taux_occupation_moyen": round(float(l["taux_occupation"] or 0), 3),
                "duree_remplissage_moyenne_minutes": (
                    round(float(l["remplissage_moyen"]), 1)
                    if l["remplissage_moyen"] is not None else None
                ),
            }
            for l in par_destination
        ],
        "par_creneau": [
            {
                "creneau_heure": int(l["creneau_heure"]),
                "departs": int(l["departs"]),
                "voyageurs": int(l["voyageurs"] or 0),
            }
            for l in par_creneau
        ],
        "reservations_par_etat": {l["etat"]: int(l["n"]) for l in reservations},
    }


def taux_arrivee_par_destination() -> list[dict[str, Any]]:
    resultat = []
    for destination in repo.destinations():
        stats = taux_arrivee(int(destination["id"]))
        resultat.append({"destination": destination["ville"], **stats})
    return resultat


def informations_departs(destination: Optional[str] = None) -> list[dict[str, Any]]:
    """Ordre de départ par destination : file d'attente et estimation."""
    destinations = (
        [repo.destination_par_ville(destination)] if destination else repo.destinations()
    )
    sortie = []
    for dest in destinations:
        if dest is None:
            raise RessourceIntrouvable(f"Destination « {destination} » inconnue.")
        louages = repo.louages(destination=dest["ville"], actifs_seulement=True)
        sortie.append(
            {
                "destination": dest["ville"],
                "ville_depart": parametres.ville,
                "tarif_dt": float(dest["tarif_dt"]),
                "duree_minutes": int(dest["duree_minutes"]),
                "file": [
                    {
                        "rang": index + 1,
                        "louage_id": louage_service.id_global(int(l["id"])),
                        "immatriculation": l["immatriculation"],
                        "etat": l["etat"],
                        "places_libres": louage_service.places_libres(l),
                        "places_occupees": int(l["places_occupees"]),
                        "capacite": int(l["capacite"]),
                    }
                    for index, l in enumerate(louages)
                ],
            }
        )
    return sortie
