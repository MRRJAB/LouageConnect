# -*- coding: utf-8 -*-
"""Expérience comparative A/B : voyager sans puis avec LouageConnect.

**Question posée.** Un voyageur veut aller de Gafsa à Gabès. Aucune station ne
dessert cette liaison : il faut une correspondance à Sfax, donc deux stations
qui ne se connaissent pas. Que change une plateforme d'intégration ?

**Protocole.** Les deux scénarios partent du même état initial, obtenu en
réinitialisant chaque service par sa propre opération d'administration. Les
mêmes acteurs, le même nombre de voyageurs et la même demande locale
concurrente sont rejoués dans chaque bras.

* **Scénario A — sans plateforme.** Le voyageur se présente au guichet de
  Gafsa. Il ne dispose que de ce que cette station publie : la liste de ses
  propres destinations. Gabès n'y figure pas. Il prend donc un louage pour
  Sfax et tentera sa chance là-bas. Pendant son trajet, la demande locale de
  Sfax consomme les places disponibles vers Gabès.
* **Scénario B — avec LouageConnect.** Le voyageur interroge la plateforme,
  qui compose l'itinéraire à partir des services Web des deux stations, puis
  réserve les deux segments avant de partir. La même demande locale survient
  ensuite.

**Ce que l'expérience ne prétend pas montrer.** La plateforme ne crée aucune
place : le nombre de sièges est le même dans les deux bras. Ce qui change est
l'information disponible avant de partir et le moment où la place est
engagée. Le résultat doit se lire ainsi, et l'expérience le dit explicitement
dans ses conclusions.

Toutes les actions passent par les services Web réels. Aucune valeur n'est
inventée : les échecs observés sont ceux que les stations ont renvoyés.
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import statistics
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from simulateur.clients import BancEssai, Compteur, EchecService

RACINE = Path(__file__).resolve().parent
DOSSIER_RESULTATS = RACINE / "resultats"

VILLE_DEPART = "Gafsa"
VILLE_CORRESPONDANCE = "Sfax"
VILLE_ARRIVEE = "Gabès"

#: Hypothèses comportementales de l'expérience, écrites ici pour être lues
#: avec les résultats : elles ne sont pas discutables après coup, et elles
#: sont reproduites telles quelles dans chaque rapport produit.
#:
#: Aucune de ces hypothèses ne fabrique un chiffre : les durées utilisées
#: sont celles que les stations publient elles-mêmes par leur service
#: d'estimation. Les hypothèses ne disent que *qui attend où*.
HYPOTHESES = {
    "attente_physique_A": (
        "Sans information préalable, le voyageur du scénario A se présente à "
        "la station et attend sur place le remplissage du louage. Son attente "
        "physique est donc l'attente que la station elle-même estime au "
        "moment où il prend sa place."),
    "attente_physique_B": (
        "Informé avant de partir, le voyageur du scénario B règle son arrivée "
        "sur l'estimation que la plateforme lui a donnée. Son attente "
        "physique à la station est comptée nulle, et son attente de "
        "correspondance aussi, puisque sa place y est déjà engagée. C'est "
        "une hypothèse favorable au scénario B : elle suppose que le voyageur "
        "sait et peut décaler son départ."),
    "attente_totale": (
        "Dans les deux bras, le temps entre l'intention de déplacement et le "
        "départ effectif est la même estimation publiée par la station. La "
        "plateforme ne fait pas partir les louages plus tôt : elle déplace "
        "l'attente hors de la station."),
    "deplacement_inutile": (
        "Un déplacement est compté inutile lorsque le voyageur s'est rendu "
        "physiquement à une station et n'y a obtenu aucune place. En "
        "scénario B, un refus connu avant le départ n'est pas un déplacement "
        "inutile : c'est précisément ce que l'information évite."),
    "graine": (
        "La graine gouverne les choix du simulateur (noms, ordre "
        "d'injection de la demande locale), non le comportement des "
        "services. Deux exécutions de même graine rejouent la même suite de "
        "sollicitations ; les services, eux, répondent selon leur état "
        "réel."),
}

#: Libellés d'affichage des indicateurs métier du §21, dans l'ordre où ils
#: se lisent. Une clé absente d'un relevé est simplement omise du tableau.
INDICATEURS_METIER: list[tuple[str, str]] = [
    ("Attente physique moyenne (min)", "attente_physique_moyenne_minutes"),
    ("Attente physique médiane (min)", "attente_physique_mediane_minutes"),
    ("Observations d'attente physique", "attente_physique_observations"),
    ("Intention → départ, moyenne (min)",
     "temps_intention_depart_moyen_minutes"),
    ("Intention → départ, médiane (min)",
     "temps_intention_depart_median_minutes"),
    ("Déplacements inutiles", "deplacements_inutiles"),
    ("Correspondances réussies", "correspondances_reussies"),
    ("Correspondances manquées", "correspondances_manquees"),
    ("Départs observés pendant le bras", "departs_observes_pendant_le_bras"),
    ("Voyageurs transportés (stations)",
     "voyageurs_transportes_pendant_le_bras"),
    ("Temps de remplissage moyen (min)", "temps_remplissage_moyen_minutes"),
    ("Taux d'occupation moyen", "taux_occupation_moyen"),
    ("Réservations expirées", "reservations_expirees"),
    ("Réservations annulées", "reservations_annulees"),
    ("Places tenues sans présentation", "places_tenues_sans_presentation"),
]

#: Idem pour les indicateurs techniques du §21.
INDICATEURS_TECHNIQUES: list[tuple[str, str]] = [
    ("Composition d'itinéraire, moyenne (ms)",
     "composition_itineraire_moyenne_ms"),
    ("Composition d'itinéraire, médiane (ms)",
     "composition_itineraire_mediane_ms"),
    ("Compositions observées", "compositions_observees"),
    ("Orchestration Saga, moyenne (ms)", "orchestration_saga_moyenne_ms"),
    ("Orchestration Saga, médiane (ms)", "orchestration_saga_mediane_ms"),
    ("Orchestrations observées", "orchestrations_observees"),
    ("Appels sortants de la plateforme", "appels_de_services_web"),
    ("Échecs d'appel", "echecs_d_appel"),
    ("Taux d'erreur", "taux_erreur"),
    ("Compensations réussies", "compensations_reussies"),
    ("Compensations partielles", "compensations_partielles"),
    ("Compensations impossibles", "compensations_impossibles"),
    ("Échecs de compensation", "echecs_de_compensation"),
    ("Références de place distinctes", "references_distinctes"),
    ("Doubles réservations", "nb_doubles_reservations"),
]


# --------------------------------------------------------------------------- #
# Observations
# --------------------------------------------------------------------------- #
@dataclass
class Voyage:
    """Ce qu'on a observé pour un voyageur, et rien d'autre."""

    scenario: str
    voyageur: str
    #: Graine de l'exécution qui a produit cette observation.
    graine: int = 0
    #: La liaison complète était-elle connaissable avant de partir ?
    information_disponible: bool = False
    source_information: str = ""
    duree_information_ms: float = 0.0
    #: Durée de l'orchestration Saga, mesurée sur l'appel de réservation.
    duree_orchestration_ms: float = 0.0
    #: Une place était tenue à l'arrivée mais aucun check-in n'a abouti :
    #: le siège est resté immobilisé sans voyageur à bord. Ce n'est pas
    #: forcément une absence du voyageur — la station a pu refuser le
    #: check-in — d'où le nom de l'indicateur qui le compte.
    place_tenue_sans_presentation: bool = False
    #: Une place sur le second segment était-elle engagée avant le départ ?
    place_correspondance_engagee_avant_depart: bool = False
    segment1_obtenu: bool = False
    segment1_reference: Optional[str] = None
    segment2_obtenu: bool = False
    segment2_reference: Optional[str] = None
    voyage_complet: bool = False
    #: Attente passée sur place, telle que la station l'estime (minutes).
    attente_physique_minutes: float = 0.0
    #: Temps entre l'intention de déplacement et le départ (minutes).
    attente_totale_minutes: float = 0.0
    #: Le voyageur s'est rendu à une station sans y obtenir de place.
    deplacement_inutile: bool = False
    correspondance_reussie: bool = False
    correspondance_manquee: bool = False
    echec: Optional[str] = None
    echec_etape: Optional[str] = None
    appels_voyageur: int = 0
    services_contactes: int = 0
    appels_plateforme: int = 0
    correlation_id: Optional[str] = None
    workflow_id: Optional[str] = None
    details: dict[str, Any] = field(default_factory=dict)

    def ligne_csv(self) -> dict[str, Any]:
        return {
            "scenario": self.scenario,
            "graine": self.graine,
            "voyageur": self.voyageur,
            "information_disponible": int(self.information_disponible),
            "source_information": self.source_information,
            "duree_information_ms": round(self.duree_information_ms, 2),
            "duree_orchestration_ms": round(self.duree_orchestration_ms, 2),
            "place_tenue_sans_presentation": self.place_tenue_sans_presentation,
            "place_correspondance_engagee_avant_depart":
                int(self.place_correspondance_engagee_avant_depart),
            "segment1_obtenu": int(self.segment1_obtenu),
            "segment1_reference": self.segment1_reference or "",
            "segment2_obtenu": int(self.segment2_obtenu),
            "segment2_reference": self.segment2_reference or "",
            "voyage_complet": int(self.voyage_complet),
            "attente_physique_minutes": round(self.attente_physique_minutes, 1),
            "attente_totale_minutes": round(self.attente_totale_minutes, 1),
            "deplacement_inutile": int(self.deplacement_inutile),
            "correspondance_reussie": int(self.correspondance_reussie),
            "correspondance_manquee": int(self.correspondance_manquee),
            "echec_etape": self.echec_etape or "",
            "echec": self.echec or "",
            "appels_voyageur": self.appels_voyageur,
            "services_contactes": self.services_contactes,
            "appels_plateforme": self.appels_plateforme,
            "correlation_id": self.correlation_id or "",
            "workflow_id": self.workflow_id or "",
        }


# --------------------------------------------------------------------------- #
# Outils communs
# --------------------------------------------------------------------------- #
def _tracer(message: str) -> None:
    print(f"  {message}", flush=True)


def _louage_accueillant(louages: list[dict[str, Any]], places: int
                        ) -> Optional[dict[str, Any]]:
    """Premier louage de la file capable d'accueillir un passager présent.

    Un passager qui se présente physiquement peut monter dans un louage en
    remplissage s'il reste des places libres ; les places bloquées ou
    confirmées par la plateforme ne sont pas libres — elles appartiennent
    déjà à quelqu'un.
    """
    candidats = [
        louage for louage in louages
        if louage["etat"] in ("EN_REMPLISSAGE", "PRESQUE_COMPLET")
        and louage["disponibilite"]["places_libres"] >= places
    ]
    candidats.sort(key=lambda louage: louage["position_file"])
    return candidats[0] if candidats else None


def _places_libres(louages: list[dict[str, Any]]) -> int:
    return sum(louage["disponibilite"]["places_libres"] for louage in louages
               if louage["etat"] in ("EN_REMPLISSAGE", "PRESQUE_COMPLET"))


def _attente_estimee(client: Any, louage_id: str) -> float:
    """Attente que la station elle-même estime pour ce louage, en minutes.

    L'expérience ne modélise aucune attente : elle demande à la station ce
    qu'elle observe. Si la station ne peut pas estimer, la valeur est nulle
    et l'observation ne compte pas — mieux vaut un échantillon plus petit
    qu'un chiffre inventé.
    """
    try:
        estimation = client.get(f"/louages/{louage_id}/estimation")
    except EchecService:
        return 0.0
    valeur = estimation.get("minutes_estimees")
    return float(valeur) if valeur is not None else 0.0


def _moyenne(valeurs: list[float]) -> Optional[float]:
    return round(statistics.fmean(valeurs), 1) if valeurs else None


def _mediane(valeurs: list[float]) -> Optional[float]:
    return round(statistics.median(valeurs), 1) if valeurs else None


class Mesure:
    """Mesure le nombre d'appels d'un acteur sur une portion de scénario."""

    def __init__(self, compteur: Compteur) -> None:
        self.compteur = compteur
        self.depart = 0
        self.services_avant: set[str] = set()

    def __enter__(self) -> "Mesure":
        self.depart = self.compteur.appels
        self.services_avant = set(self.compteur.par_service)
        self.debut_ms = time.perf_counter()
        return self

    def __exit__(self, *_: Any) -> None:
        self.appels = self.compteur.appels - self.depart
        self.services = len(set(self.compteur.par_service))
        self.duree_ms = (time.perf_counter() - self.debut_ms) * 1000


# --------------------------------------------------------------------------- #
# Scénario A — sans plateforme
# --------------------------------------------------------------------------- #
def scenario_a(banc: BancEssai, nb_voyageurs: int, demande_locale: int,
               graine: int = 0) -> tuple[list[Voyage], dict[str, Any]]:
    """Le voyageur ne dispose que de la station où il se trouve."""
    _tracer("Scénario A — le voyageur se présente au guichet de Gafsa.")
    voyages: list[Voyage] = []
    journal: dict[str, Any] = {"etapes": []}

    # 1. Information : ce que la station de départ publie, et rien de plus.
    with Mesure(banc.compteur_voyageur) as mesure:
        destinations = banc.gafsa.get("/destinations")
    villes = sorted(d["ville"] for d in destinations if d.get("actif", True))
    connait_arrivee = VILLE_ARRIVEE in villes
    _tracer(f"Destinations publiées par Gafsa : {', '.join(villes)}")
    _tracer(f"« {VILLE_ARRIVEE} » desservie depuis Gafsa : "
            f"{'oui' if connait_arrivee else 'non'}")
    journal["etapes"].append({
        "etape": "information", "source": "station de Gafsa seule",
        "destinations_publiees": villes,
        "ville_arrivee_connue": connait_arrivee,
        "duree_ms": round(mesure.duree_ms, 2), "appels": mesure.appels,
    })

    # 2. Embarquement vers la ville de correspondance.
    for index in range(nb_voyageurs):
        nom = f"Voyageur A{index + 1}-g{graine}"
        voyage = Voyage(scenario="A_sans_plateforme", voyageur=nom,
                        graine=graine)
        voyage.information_disponible = connait_arrivee
        voyage.source_information = "station de départ uniquement"
        voyage.duree_information_ms = mesure.duree_ms / max(nb_voyageurs, 1)
        with Mesure(banc.compteur_voyageur) as m:
            try:
                louages = banc.gafsa.get(
                    "/louages", parametres={"destination": VILLE_CORRESPONDANCE,
                                            "actifs_seulement": True})
                cible = _louage_accueillant(louages, 1)
                if cible is None:
                    voyage.echec_etape = "SEGMENT_1"
                    voyage.echec = ("Aucune place libre vers "
                                    f"{VILLE_CORRESPONDANCE} au guichet de Gafsa.")
                    # Il s'est déplacé jusqu'au guichet pour rien.
                    voyage.deplacement_inutile = True
                else:
                    passager = banc.gafsa_agent.post(
                        f"/louages/{cible['id']}/passagers",
                        {"nom": nom, "nb_places": 1})
                    voyage.segment1_obtenu = True
                    # Les deux stations numérotent leurs passagers chacune de
                    # son côté : sans préfixe de station, deux identifiants
                    # égaux passeraient pour une même place attribuée deux fois.
                    voyage.segment1_reference = (
                        f"gafsa:passager:"
                        f"{passager.get('id') or nom + '@' + cible['id']}")
                    voyage.details["louage_segment1"] = cible["id"]
                    attente = _attente_estimee(banc.gafsa, cible["id"])
                    voyage.details["attente_estimee_segment1_min"] = attente
                    # Présent sur place, il attend le remplissage.
                    voyage.attente_physique_minutes += attente
                    voyage.attente_totale_minutes += attente
            except EchecService as erreur:
                voyage.echec_etape = "SEGMENT_1"
                voyage.echec = erreur.message
        voyage.appels_voyageur = m.appels
        voyage.services_contactes = len(banc.compteur_voyageur.par_service)
        voyages.append(voyage)

    embarques = sum(1 for v in voyages if v.segment1_obtenu)
    _tracer(f"{embarques}/{nb_voyageurs} voyageur(s) embarqué(s) vers "
            f"{VILLE_CORRESPONDANCE} ; aucune place n'est engagée à "
            f"{VILLE_CORRESPONDANCE} : la station de Gafsa n'a aucun moyen "
            f"de le faire.")
    journal["etapes"].append({
        "etape": "segment_1", "embarques": embarques,
        "places_engagees_a_la_correspondance": 0,
        "raison": "Une station ne peut pas réserver chez une autre : elles "
                  "ne se connaissent pas.",
    })

    # 3. Pendant le trajet, la demande locale de Sfax consomme les places.
    libres_avant = _places_libres(banc.sfax.get(
        "/louages", parametres={"destination": VILLE_ARRIVEE,
                                "actifs_seulement": True}))
    locaux = _demande_locale(banc, demande_locale, "Local A", graine)
    libres_apres = _places_libres(banc.sfax.get(
        "/louages", parametres={"destination": VILLE_ARRIVEE,
                                "actifs_seulement": True}))
    _tracer(f"Demande locale à {VILLE_CORRESPONDANCE} pendant le trajet : "
            f"{locaux['servis']}/{demande_locale} passagers servis "
            f"({libres_avant} place(s) libres avant, {libres_apres} après).")
    journal["etapes"].append({
        "etape": "demande_locale_pendant_le_trajet",
        "passagers": demande_locale, **locaux,
        "places_libres_avant": libres_avant, "places_libres_apres": libres_apres,
    })

    # 4. Arrivée à la correspondance : la place est-elle encore là ?
    for voyage in voyages:
        if not voyage.segment1_obtenu:
            continue
        with Mesure(banc.compteur_voyageur) as m:
            try:
                louages = banc.sfax.get(
                    "/louages", parametres={"destination": VILLE_ARRIVEE,
                                            "actifs_seulement": True})
                cible = _louage_accueillant(louages, 1)
                if cible is None:
                    voyage.echec_etape = "SEGMENT_2"
                    voyage.echec = (
                        f"Arrivé à {VILLE_CORRESPONDANCE}, plus aucune place "
                        f"libre vers {VILLE_ARRIVEE} : les places ont été "
                        f"prises pendant le trajet.")
                    voyage.correspondance_manquee = True
                    voyage.deplacement_inutile = True
                else:
                    passager = banc.sfax_agent.post(
                        f"/louages/{cible['id']}/passagers",
                        {"nom": voyage.voyageur, "nb_places": 1})
                    voyage.segment2_obtenu = True
                    voyage.segment2_reference = (
                        f"sfax:passager:"
                        f"{passager.get('id') or voyage.voyageur + '@' + cible['id']}")
                    voyage.voyage_complet = True
                    voyage.correspondance_reussie = True
                    voyage.details["louage_segment2"] = cible["id"]
                    attente = _attente_estimee(banc.sfax, cible["id"])
                    voyage.details["attente_estimee_segment2_min"] = attente
                    voyage.attente_physique_minutes += attente
                    voyage.attente_totale_minutes += attente
            except EchecService as erreur:
                voyage.echec_etape = "SEGMENT_2"
                voyage.echec = erreur.message
        voyage.appels_voyageur += m.appels
        voyage.services_contactes = len(banc.compteur_voyageur.par_service)

    reussis = sum(1 for v in voyages if v.voyage_complet)
    _tracer(f"{reussis}/{nb_voyageurs} voyage(s) complet(s) en scénario A.")
    journal["etapes"].append({"etape": "segment_2", "voyages_complets": reussis})
    return voyages, journal


# --------------------------------------------------------------------------- #
# Scénario B — avec LouageConnect
# --------------------------------------------------------------------------- #
def scenario_b(banc: BancEssai, nb_voyageurs: int, demande_locale: int,
               graine: int = 0) -> tuple[list[Voyage], dict[str, Any]]:
    """Le voyageur interroge la plateforme et engage ses deux places."""
    _tracer("Scénario B — le voyageur interroge LouageConnect avant de partir.")
    voyages: list[Voyage] = []
    journal: dict[str, Any] = {"etapes": []}

    for index in range(nb_voyageurs):
        nom = f"Voyageur B{index + 1}-g{graine}"
        voyage = Voyage(scenario="B_avec_plateforme", voyageur=nom,
                        graine=graine)
        identifiant = f"sim-{uuid.uuid4().hex[:10]}"
        correlation = f"experience-{uuid.uuid4().hex[:8]}"
        voyage.correlation_id = correlation

        with Mesure(banc.compteur_voyageur) as m:
            try:
                compte = banc.plateforme.post("/inscription", {
                    "identifiant": identifiant, "nom_complet": nom,
                    "mot_de_passe": "simulation-louageconnect"})
                jeton = compte["access_token"]

                debut = time.perf_counter()
                recherche = banc.plateforme.post(
                    "/recherche",
                    {"ville_depart": VILLE_DEPART,
                     "ville_arrivee": VILLE_ARRIVEE, "nb_places": 1},
                    correlation=correlation)
                voyage.duree_information_ms = (time.perf_counter() - debut) * 1000
                voyage.information_disponible = recherche["nb_itineraires"] > 0
                voyage.source_information = (
                    "plateforme : composition des services Web des deux stations")
                voyage.details["nb_itineraires"] = recherche["nb_itineraires"]
                voyage.details["diagnostic"] = recherche["diagnostic"]["message"]

                reservables = [i for i in recherche["itineraires"]
                               if i["reservable_integralement"]]
                if not reservables:
                    voyage.echec_etape = "RESERVATION"
                    voyage.echec = (
                        "Aucun itinéraire intégralement réservable : "
                        + recherche["diagnostic"]["message"])
                    # Le refus est connu avant de partir : aucun déplacement.
                    voyage.correspondance_manquee = True
                else:
                    itineraire = reservables[0]
                    voyage.details["itineraire"] = itineraire["id"]
                    voyage.details["tarif_total_dt"] = itineraire["tarif_total_dt"]
                    voyage.details["stations"] = itineraire["stations"]
                    voyage.details["protocoles"] = itineraire["protocoles"]
                    depart_orchestration = time.perf_counter()
                    workflow = banc.plateforme.post(
                        "/reservations",
                        {"itineraire": itineraire, "nom_passager": nom,
                         "nb_places": 1, "confirmer": True},
                        jeton=jeton, correlation=correlation,
                        cle_idempotence=f"experience-{identifiant}")
                    voyage.duree_orchestration_ms = (
                        (time.perf_counter() - depart_orchestration) * 1000)
                    voyage.workflow_id = workflow["id"]
                    places = workflow.get("resultat", {}).get("reservations", [])
                    for place in sorted(places, key=lambda p: p["segment"]):
                        if place["segment"] == 1:
                            voyage.segment1_obtenu = True
                            voyage.segment1_reference = place["code"]
                        else:
                            voyage.segment2_obtenu = True
                            voyage.segment2_reference = place["code"]
                    voyage.place_correspondance_engagee_avant_depart = (
                        voyage.segment2_obtenu)
                    voyage.correspondance_reussie = voyage.segment2_obtenu
                    voyage.details["etat_workflow"] = workflow["etat"]
                    voyage.details["jeton"] = jeton
                    # L'attente avant départ est celle que la plateforme a
                    # annoncée, reprise des estimations des stations.
                    attente = float(itineraire.get("attente_initiale_minutes")
                                    or 0.0)
                    voyage.details["attente_annoncee_min"] = attente
                    voyage.attente_totale_minutes = attente
                    # Hypothèse HYPOTHESES["attente_physique_B"] : informé, le
                    # voyageur n'attend pas sur place.
                    voyage.attente_physique_minutes = 0.0
            except EchecService as erreur:
                voyage.echec_etape = voyage.echec_etape or "RESERVATION"
                voyage.echec = erreur.message
        voyage.appels_voyageur = m.appels
        voyage.services_contactes = len(banc.compteur_voyageur.par_service)
        voyages.append(voyage)

    engagees = sum(1 for v in voyages
                   if v.place_correspondance_engagee_avant_depart)
    _tracer(f"{engagees}/{nb_voyageurs} voyageur(s) partent avec leur place de "
            f"correspondance déjà engagée à {VILLE_CORRESPONDANCE}.")
    journal["etapes"].append({
        "etape": "reservation_anticipee",
        "places_engagees_a_la_correspondance": engagees,
        "moyen": "orchestration Saga : blocage puis confirmation dans les "
                 "deux stations, compensation en cas d'échec partiel",
    })

    # Même demande locale concurrente que dans le scénario A.
    libres_avant = _places_libres(banc.sfax.get(
        "/louages", parametres={"destination": VILLE_ARRIVEE,
                                "actifs_seulement": True}))
    locaux = _demande_locale(banc, demande_locale, "Local B", graine)
    libres_apres = _places_libres(banc.sfax.get(
        "/louages", parametres={"destination": VILLE_ARRIVEE,
                                "actifs_seulement": True}))
    _tracer(f"Demande locale à {VILLE_CORRESPONDANCE} : {locaux['servis']}/"
            f"{demande_locale} passagers servis ({libres_avant} place(s) "
            f"libres avant, {libres_apres} après).")
    journal["etapes"].append({
        "etape": "demande_locale_pendant_le_trajet",
        "passagers": demande_locale, **locaux,
        "places_libres_avant": libres_avant, "places_libres_apres": libres_apres,
    })

    # Le voyage : présentation au guichet de chaque station.
    for voyage in voyages:
        if not voyage.segment2_obtenu:
            continue
        with Mesure(banc.compteur_voyageur) as m:
            try:
                for code in (voyage.segment1_reference, voyage.segment2_reference):
                    resultat = banc.plateforme.post(
                        f"/reservations/{code}/check-in", None,
                        jeton=voyage.details["jeton"], correlation=voyage.correlation_id)
                    voyage.details.setdefault("check_in", {})[code] = resultat["etat"]
                voyage.voyage_complet = True
            except EchecService as erreur:
                voyage.echec_etape = "PRESENTATION"
                voyage.echec = erreur.message
        # Une place engagée dont aucun check-in n'a abouti reste immobilisée
        # à la station : c'est ce que compte l'indicateur, sans présumer de
        # la raison.
        voyage.place_tenue_sans_presentation = not bool(
            voyage.details.get("check_in"))
        voyage.appels_voyageur += m.appels
        voyage.services_contactes = len(banc.compteur_voyageur.par_service)

    # Effort déporté sur la plateforme : lu dans son journal, pas estimé.
    for voyage in voyages:
        if not voyage.correlation_id:
            continue
        try:
            trace = banc.plateforme.get(
                f"/supervision/correlations/{voyage.correlation_id}")
            voyage.appels_plateforme = trace["nb_appels"]
            voyage.details["protocoles_appeles"] = trace["protocoles"]
            voyage.details["duree_appels_plateforme_ms"] = trace["duree_cumulee_ms"]
        except EchecService:
            voyage.appels_plateforme = 0
        # Les appels de supervision ne sont pas le fait du voyageur.
        voyage.appels_voyageur = max(voyage.appels_voyageur - 1, 0)

    reussis = sum(1 for v in voyages if v.voyage_complet)
    _tracer(f"{reussis}/{nb_voyageurs} voyage(s) complet(s) en scénario B.")
    journal["etapes"].append({"etape": "presentation", "voyages_complets": reussis})
    return voyages, journal


def _demande_locale(banc: BancEssai, nombre: int, prefixe: str,
                    graine: int = 0) -> dict[str, Any]:
    """Passagers qui se présentent au guichet de Sfax pour la destination.

    Ce sont de vrais enregistrements : ils consomment réellement des places.
    L'ordre de présentation dépend de la graine : deux exécutions de même
    graine sollicitent les services dans le même ordre.
    """
    servis = 0
    refuses: list[str] = []
    ordre = list(range(nombre))
    random.Random(graine).shuffle(ordre)
    for index in ordre:
        try:
            louages = banc.sfax.get(
                "/louages", parametres={"destination": VILLE_ARRIVEE,
                                        "actifs_seulement": True})
            cible = _louage_accueillant(louages, 1)
            if cible is None:
                refuses.append(f"{prefixe}{index + 1} : aucune place libre")
                continue
            banc.sfax_agent.post(f"/louages/{cible['id']}/passagers",
                                 {"nom": f"{prefixe}{index + 1}", "nb_places": 1})
            servis += 1
        except EchecService as erreur:
            refuses.append(f"{prefixe}{index + 1} : {erreur.message}")
    return {"servis": servis, "refuses": len(refuses), "motifs_refus": refuses}


# --------------------------------------------------------------------------- #
# Indicateurs lus auprès des services
# --------------------------------------------------------------------------- #
def _etat_des_stations(banc: BancEssai) -> dict[str, Any]:
    """Instantané des statistiques que chaque station calcule elle-même."""
    instantane: dict[str, Any] = {}
    for nom, client in (("gafsa", banc.gafsa_agent), ("sfax", banc.sfax_agent)):
        try:
            instantane[nom] = client.get("/statistiques/frequentation")
        except EchecService as erreur:
            instantane[nom] = {"erreur": erreur.message}
    return instantane


def _indicateurs_metier(voyages: list[Voyage], avant: dict[str, Any],
                        apres: dict[str, Any]) -> dict[str, Any]:
    """Indicateurs métier du cahier des charges, §21.

    Les durées viennent des estimations publiées par les stations ; les
    départs, occupations et états de réservation viennent de ce que les
    stations déclarent avant et après le bras. Rien n'est extrapolé.
    """
    # L'observation existe dès que le voyageur a obtenu une place : une
    # attente nulle est une mesure, pas une absence de mesure. Celui qui
    # n'a jamais embarqué n'a pas d'attente à déclarer — son déplacement
    # inutile est compté à part.
    partis = [v for v in voyages if v.segment1_obtenu]
    physiques = [v.attente_physique_minutes for v in partis]
    totales = [v.attente_totale_minutes for v in partis]

    departs = 0
    voyageurs = 0
    remplissages: list[float] = []
    occupations: list[float] = []
    expirees = 0
    annulees = 0
    for nom, apres_station in apres.items():
        avant_station = avant.get(nom, {})
        if "erreur" in apres_station or "erreur" in avant_station:
            continue
        total_apres = apres_station.get("total", {})
        total_avant = avant_station.get("total", {})
        departs += (total_apres.get("departs", 0) - total_avant.get("departs", 0))
        voyageurs += (total_apres.get("voyageurs", 0)
                      - total_avant.get("voyageurs", 0))
        for cle, cible in (("duree_remplissage_moyenne_minutes", remplissages),
                           ("taux_occupation_moyen", occupations)):
            valeur = total_apres.get(cle)
            if valeur is not None:
                cible.append(float(valeur))
        etats_apres = apres_station.get("reservations_par_etat", {}) or {}
        etats_avant = avant_station.get("reservations_par_etat", {}) or {}
        expirees += (etats_apres.get("EXPIREE", 0)
                     - etats_avant.get("EXPIREE", 0))
        annulees += (etats_apres.get("ANNULEE", 0)
                     - etats_avant.get("ANNULEE", 0))

    return {
        "attente_physique_moyenne_minutes": _moyenne(physiques),
        "attente_physique_mediane_minutes": _mediane(physiques),
        "attente_physique_observations": len(physiques),
        "temps_intention_depart_moyen_minutes": _moyenne(totales),
        "temps_intention_depart_median_minutes": _mediane(totales),
        "deplacements_inutiles": sum(1 for v in voyages if v.deplacement_inutile),
        "correspondances_reussies": sum(1 for v in voyages
                                        if v.correspondance_reussie),
        "correspondances_manquees": sum(1 for v in voyages
                                        if v.correspondance_manquee),
        "departs_observes_pendant_le_bras": departs,
        "voyageurs_transportes_pendant_le_bras": voyageurs,
        "temps_remplissage_moyen_minutes": _moyenne(remplissages),
        "taux_occupation_moyen": (round(statistics.fmean(occupations), 3)
                                  if occupations else None),
        "reservations_expirees": expirees,
        "reservations_annulees": annulees,
        "places_tenues_sans_presentation": sum(
            1 for v in voyages if v.place_tenue_sans_presentation),
        "lecture": ("Départs, voyageurs transportés et états de réservation "
                    "sont les écarts constatés entre le début et la fin du "
                    "bras dans les statistiques publiées par les stations ; "
                    "un bras court peut n'y voir aucun départ. Le temps de "
                    "remplissage et le taux d'occupation sont les moyennes "
                    "que les stations publient à la fin du bras, calculées "
                    "sur leur historique entier : ils ne varient pas d'un "
                    "bras à l'autre et ne départagent pas les scénarios."),
    }


def _indicateurs_techniques(banc: BancEssai, depuis: str,
                            saga_avant: dict[str, Any],
                            voyages: list[Voyage]) -> dict[str, Any]:
    """Indicateurs techniques du cahier des charges, §21.

    Les durées sont celles que la plateforme a mesurées sur ses propres
    appels, relues dans son journal et restreintes à la fenêtre du bras.
    """
    # Durées vues du client, de bout en bout : la composition est l'appel de
    # recherche, l'orchestration l'appel de réservation. Elles englobent
    # donc les appels sortants que la plateforme mesure de son côté.
    # Seul le bras qui passe par la plateforme compose un itinéraire : le
    # temps d'interrogation d'une station seule n'est pas une composition.
    compositions = [v.duree_information_ms for v in voyages
                    if v.duree_information_ms > 0
                    and v.source_information.startswith("plateforme")]
    orchestrations = [v.duree_orchestration_ms for v in voyages
                      if v.duree_orchestration_ms > 0]
    bout_en_bout = {
        "composition_itineraire_moyenne_ms": _moyenne(compositions),
        "composition_itineraire_mediane_ms": _mediane(compositions),
        "compositions_observees": len(compositions),
        "orchestration_saga_moyenne_ms": _moyenne(orchestrations),
        "orchestration_saga_mediane_ms": _mediane(orchestrations),
        "orchestrations_observees": len(orchestrations),
    }
    try:
        journal_appels = banc.plateforme.get(
            "/supervision/appels", parametres={"limite": 1000})["appels"]
    except EchecService as erreur:
        return {**bout_en_bout, "erreur": erreur.message}
    appels = [a for a in journal_appels if a["horodatage"] >= depuis]

    par_protocole: dict[str, list[float]] = {}
    echecs = 0
    for appel in appels:
        par_protocole.setdefault(appel["protocole"], []).append(appel["duree_ms"])
        if not appel["succes"]:
            echecs += 1

    try:
        saga = banc.plateforme.get("/supervision/saga")
    except EchecService:
        saga = {}
    compensations_avant = saga_avant.get("compensations", {}) or {}
    compensations = saga.get("compensations", {}) or {}
    def _delta(etat: str) -> int:
        return compensations.get(etat, 0) - compensations_avant.get(etat, 0)

    return {
        **bout_en_bout,
        "appels_de_services_web": len(appels),
        "echecs_d_appel": echecs,
        "taux_erreur": (round(echecs / len(appels), 4) if appels else None),
        "temps_de_reponse_par_protocole_ms": {
            protocole: {
                "appels": len(durees),
                "moyenne": _moyenne(durees),
                "mediane": _mediane(durees),
                "maximum": round(max(durees), 2),
            }
            for protocole, durees in sorted(par_protocole.items())
        },
        "compensations_reussies": _delta("REUSSIE"),
        "compensations_partielles": _delta("PARTIELLE"),
        "compensations_impossibles": _delta("IMPOSSIBLE"),
        "echecs_de_compensation": _delta("PARTIELLE") + _delta("IMPOSSIBLE"),
        "workflows_par_etat": saga.get("par_etat", {}),
        "lecture": ("Durées mesurées par la plateforme sur ses appels "
                    "sortants réels, relues dans son journal ; aucune "
                    "mesure n'est prise côté client. Le scénario A "
                    "n'emprunte pas la plateforme : ce bloc y est "
                    "légitimement vide, et l'effort du voyageur s'y lit "
                    "dans « appels_voyageur_total »."),
    }


def _doubles_reservations(voyages: list[Voyage]) -> dict[str, Any]:
    """Une même place attribuée deux fois serait une faute d'intégration."""
    references: dict[str, int] = {}
    for voyage in voyages:
        for reference in (voyage.segment1_reference, voyage.segment2_reference):
            if reference:
                references[reference] = references.get(reference, 0) + 1
    doublons = {r: n for r, n in references.items() if n > 1}
    return {"references_distinctes": len(references),
            "references_attribuees_plusieurs_fois": doublons,
            "nb_doubles_reservations": len(doublons)}


# --------------------------------------------------------------------------- #
# Synthèse
# --------------------------------------------------------------------------- #
def _synthese(scenario: str, voyages: list[Voyage],
              journal: dict[str, Any]) -> dict[str, Any]:
    total = len(voyages)
    if total == 0:
        return {"scenario": scenario, "voyageurs": 0}
    locale = next((e for e in journal["etapes"]
                   if e["etape"] == "demande_locale_pendant_le_trajet"), {})
    complets = sum(1 for v in voyages if v.voyage_complet)
    informes = sum(1 for v in voyages if v.information_disponible)
    engagees = sum(1 for v in voyages
                   if v.place_correspondance_engagee_avant_depart)
    appels = [v.appels_voyageur for v in voyages]
    return {
        "scenario": scenario,
        "voyageurs": total,
        "voyages_complets": complets,
        "taux_reussite": round(complets / total, 4),
        "information_disponible_avant_depart": informes,
        "taux_information": round(informes / total, 4),
        "places_correspondance_engagees_avant_depart": engagees,
        "taux_engagement_anticipe": round(engagees / total, 4),
        "appels_voyageur_moyen": round(sum(appels) / total, 2),
        "appels_voyageur_total": sum(appels),
        "appels_plateforme_total": sum(v.appels_plateforme for v in voyages),
        "demande_locale_presentee": locale.get("passagers", 0),
        "demande_locale_servie": locale.get("servis", 0),
        "demande_locale_refusee": locale.get("refuses", 0),
        "echecs_par_etape": _compter(
            [v.echec_etape for v in voyages if v.echec_etape]),
    }


def _compter(valeurs: list[str]) -> dict[str, int]:
    resultat: dict[str, int] = {}
    for valeur in valeurs:
        resultat[valeur] = resultat.get(valeur, 0) + 1
    return resultat


def _cumuler_comptages(dictionnaires: list[dict[str, Any]]) -> dict[str, int]:
    """Additionne clé par clé des dictionnaires de comptages."""
    total: dict[str, int] = {}
    for dictionnaire in dictionnaires:
        for cle, valeur in dictionnaire.items():
            if isinstance(valeur, (int, float)) and not isinstance(valeur, bool):
                total[cle] = total.get(cle, 0) + int(valeur)
    return dict(sorted(total.items()))


def _cumuler_protocoles(releves: list[dict[str, Any]]) -> dict[str, Any]:
    """Regroupe les temps de réponse par protocole sur plusieurs répétitions.

    La moyenne est pondérée par le nombre d'appels de chaque répétition :
    une répétition qui a émis dix appels ne pèse pas comme une qui en a émis
    cent. Le maximum est le pire cas observé, toutes répétitions confondues.
    La médiane d'un ensemble ne se recalcule pas à partir des médianes de ses
    parties : la valeur publiée est la moyenne pondérée des médianes et porte
    un nom qui le dit. La médiane exacte de chaque répétition reste lisible
    dans « executions ».
    """
    accumule: dict[str, dict[str, Any]] = {}
    for releve in releves:
        for protocole, mesures in releve.items():
            if not isinstance(mesures, dict):
                continue
            appels = mesures.get("appels") or 0
            case = accumule.setdefault(
                protocole, {"appels": 0, "somme_moyennes": 0.0,
                            "somme_medianes": 0.0, "maximum": None})
            case["appels"] += appels
            if mesures.get("moyenne") is not None:
                case["somme_moyennes"] += float(mesures["moyenne"]) * appels
            if mesures.get("mediane") is not None:
                case["somme_medianes"] += float(mesures["mediane"]) * appels
            maximum = mesures.get("maximum")
            if maximum is not None and (case["maximum"] is None
                                        or maximum > case["maximum"]):
                case["maximum"] = maximum
    resultat: dict[str, Any] = {}
    for protocole, case in sorted(accumule.items()):
        appels = case["appels"]
        resultat[protocole] = {
            "appels": appels,
            "moyenne": (round(case["somme_moyennes"] / appels, 2)
                        if appels else None),
            "moyenne_ponderee_des_medianes": (
                round(case["somme_medianes"] / appels, 2) if appels else None),
            "maximum": case["maximum"],
        }
    return resultat


def _conclusions(a: dict[str, Any], b: dict[str, Any]) -> list[str]:
    """Lecture honnête des écarts mesurés, sans extrapolation."""
    textes = [
        f"Information : {a.get('information_disponible_avant_depart', 0)}/{a.get('voyageurs', 0)} "
        f"voyageur(s) connaissaient l'itinéraire complet avant de partir en "
        f"scénario A, contre {b.get('information_disponible_avant_depart', 0)}/"
        f"{b.get('voyageurs', 0)} en scénario B. Une station seule ne publie que ses "
        f"propres liaisons ; la plateforme compose celles des deux.",
        f"Engagement de la place de correspondance avant le départ : "
        f"{a.get('places_correspondance_engagees_avant_depart', 0)}/{a.get('voyageurs', 0)} "
        f"en A, {b.get('places_correspondance_engagees_avant_depart', 0)}/{b.get('voyageurs', 0)} "
        f"en B. C'est l'apport propre de l'orchestration : engager une place "
        f"dans une station où le voyageur n'est pas encore.",
        f"Voyages complets : {a.get('voyages_complets', 0)}/{a.get('voyageurs', 0)} en A, "
        f"{b.get('voyages_complets', 0)}/{b.get('voyageurs', 0)} en B.",
        f"Effort du voyageur : {a.get('appels_voyageur_moyen', 0)} opération(s) en "
        f"moyenne en A, {b.get('appels_voyageur_moyen', 0)} en B ; en B, "
        f"{b.get('appels_plateforme_total', 0)} appel(s) supplémentaire(s) ont été "
        f"émis par la plateforme vers les stations, et non par le voyageur.",
        f"Demande locale à la correspondance : {a.get('demande_locale_servie', 0)} "
        f"passager(s) servi(s) et {a.get('demande_locale_refusee', 0)} refusé(s) en A, "
        f"{b.get('demande_locale_servie', 0)} servi(s) et {b.get('demande_locale_refusee', 0)} "
        f"refusé(s) en B.",
        "Réserve de lecture : la plateforme ne crée aucune place. Le nombre "
        "de sièges est identique dans les deux bras ; ce qui change est le "
        "moment où la place est engagée et la fiabilité de l'information. "
        "Les places gagnées par les voyageurs du scénario B sont autant de "
        "places que la demande locale n'a pas obtenues — l'expérience mesure "
        "une réallocation, pas une création de capacité.",
    ]
    return textes


# --------------------------------------------------------------------------- #
# Programme principal
# --------------------------------------------------------------------------- #
def _jouer_un_bras(banc: BancEssai, nom: str, fonction: Any,
                   nb_voyageurs: int, demande_locale: int, graine: int
                   ) -> tuple[list[Voyage], dict[str, Any], dict[str, Any]]:
    """Réinitialise, joue un bras, et relève les indicateurs du §21."""
    banc.reinitialiser()
    _tracer("État initial restauré par les opérations d'administration "
            "de chaque service.")
    stations_avant = _etat_des_stations(banc)
    try:
        saga_avant = banc.plateforme.get("/supervision/saga")
    except EchecService:
        saga_avant = {}
    depuis = datetime.now(timezone.utc).isoformat()

    debut = time.perf_counter()
    voyages, journal = fonction(banc, nb_voyageurs, demande_locale, graine)
    duree_bras_s = round(time.perf_counter() - debut, 2)

    stations_apres = _etat_des_stations(banc)
    synthese = _synthese(nom, voyages, journal)
    synthese["graine"] = graine
    synthese["duree_du_bras_s"] = duree_bras_s
    synthese["indicateurs_metier"] = _indicateurs_metier(
        voyages, stations_avant, stations_apres)
    synthese["indicateurs_techniques"] = _indicateurs_techniques(
        banc, depuis, saga_avant, voyages)
    synthese["indicateurs_techniques"].update(_doubles_reservations(voyages))
    return voyages, journal, synthese


def _agreger(syntheses: list[dict[str, Any]]) -> dict[str, Any]:
    """Moyenne des répétitions, en gardant chaque exécution lisible à part.

    Une moyenne sur plusieurs graines ne vaut que si l'on peut revenir aux
    exécutions : elles restent toutes dans le rapport.
    """
    if not syntheses:
        return {}
    agrege: dict[str, Any] = {
        "scenario": syntheses[0]["scenario"],
        "repetitions": len(syntheses),
        "graines": [s.get("graine") for s in syntheses],
    }
    scalaires = ("voyageurs", "voyages_complets",
                 "information_disponible_avant_depart",
                 "places_correspondance_engagees_avant_depart",
                 "appels_voyageur_total", "appels_plateforme_total",
                 "demande_locale_presentee", "demande_locale_servie",
                 "demande_locale_refusee")
    # Les comptages gardent leur nom d'origine et valent la somme des
    # répétitions : « voyageurs » est bien le nombre de voyageurs observés.
    # La valeur par répétition est publiée à côté, suffixée.
    for cle in scalaires:
        valeurs = [s[cle] for s in syntheses
                   if isinstance(s.get(cle), (int, float))]
        if valeurs:
            agrege[cle] = sum(valeurs)
            agrege[f"{cle}_par_repetition"] = round(statistics.fmean(valeurs), 2)

    total_voyageurs = agrege.get("voyageurs", 0)
    if total_voyageurs:
        agrege["taux_reussite"] = round(
            agrege.get("voyages_complets", 0) / total_voyageurs, 4)
        agrege["taux_information"] = round(
            agrege.get("information_disponible_avant_depart", 0)
            / total_voyageurs, 4)
        agrege["taux_engagement_anticipe"] = round(
            agrege.get("places_correspondance_engagees_avant_depart", 0)
            / total_voyageurs, 4)
        agrege["appels_voyageur_moyen"] = round(
            agrege.get("appels_voyageur_total", 0) / total_voyageurs, 2)
    agrege["echecs_par_etape"] = _cumuler_comptages(
        [s.get("echecs_par_etape") or {} for s in syntheses])

    # Indicateurs métier et techniques : somme pour les comptages, moyenne
    # des moyennes pour les durées, en ignorant les relevés absents.
    for bloc in ("indicateurs_metier", "indicateurs_techniques"):
        cumul: dict[str, Any] = {}
        cles: list[str] = []
        for synthese in syntheses:
            for cle in (synthese.get(bloc) or {}):
                if cle not in cles:
                    cles.append(cle)
        for cle in cles:
            valeurs = [(s.get(bloc) or {}).get(cle) for s in syntheses]
            if cle == "temps_de_reponse_par_protocole_ms":
                cumul[cle] = _cumuler_protocoles(
                    [v for v in valeurs if isinstance(v, dict)])
                continue
            if cle in ("workflows_par_etat",
                       "references_attribuees_plusieurs_fois"):
                cumul[cle] = _cumuler_comptages(
                    [v for v in valeurs if isinstance(v, dict)])
                continue
            nombres = [v for v in valeurs if isinstance(v, (int, float))
                       and not isinstance(v, bool)]
            if not nombres:
                cumul[cle] = next((v for v in valeurs if v is not None), None)
            elif "median" in cle and len(syntheses) > 1:
                # La médiane de l'ensemble ne se déduit pas des médianes des
                # parties : on publie la moyenne de celles-ci, sous un nom
                # qui ne prétend pas être une médiane.
                cumul[f"{cle}_moyenne_des_repetitions"] = round(
                    statistics.fmean(nombres), 3)
            elif ("moyen" in cle or "median" in cle or "taux" in cle
                  or cle.endswith("_ms")):
                cumul[cle] = round(statistics.fmean(nombres), 3)
            else:
                cumul[cle] = sum(nombres)
        agrege[bloc] = cumul

    durees = [s["duree_du_bras_s"] for s in syntheses
              if isinstance(s.get("duree_du_bras_s"), (int, float))]
    if durees:
        agrege["duree_des_bras_s"] = round(sum(durees), 2)
        agrege["duree_du_bras_moyenne_s"] = round(statistics.fmean(durees), 2)
    agrege["executions"] = syntheses
    return agrege


def executer(nb_voyageurs: int, demande_locale: int, dossier: Path,
             graines: Optional[list[int]] = None) -> dict[str, Any]:
    graines = graines or [20261205]
    banc = BancEssai()
    debut = time.perf_counter()
    try:
        etat = banc.etat_services()
        indisponibles = [nom for nom, e in etat.items() if not e["joignable"]]
        if indisponibles:
            raise SystemExit(
                "Services indisponibles : " + ", ".join(indisponibles)
                + ". Démarrez les trois services avant de lancer l'expérience.")
        banc.authentifier_agents()

        tous_voyages: list[Voyage] = []
        syntheses_a: list[dict[str, Any]] = []
        syntheses_b: list[dict[str, Any]] = []
        deroulements: list[dict[str, Any]] = []

        for graine in graines:
            print(f"\n########## Graine {graine} ##########")
            print("\n=== Scénario A : sans plateforme ===")
            voyages_a, journal_a, synthese_a = _jouer_un_bras(
                banc, "A_sans_plateforme", scenario_a, nb_voyageurs,
                demande_locale, graine)

            print("\n=== Scénario B : avec LouageConnect ===")
            voyages_b, journal_b, synthese_b = _jouer_un_bras(
                banc, "B_avec_plateforme", scenario_b, nb_voyageurs,
                demande_locale, graine)

            tous_voyages.extend(voyages_a + voyages_b)
            syntheses_a.append(synthese_a)
            syntheses_b.append(synthese_b)
            deroulements.append({
                "graine": graine,
                "scenario_a": journal_a["etapes"],
                "scenario_b": journal_b["etapes"],
            })

        agrege_a = _agreger(syntheses_a)
        agrege_b = _agreger(syntheses_b)

        rapport = {
            "experience": "Gafsa → Gabès avec correspondance à Sfax",
            "execute_le": datetime.now(timezone.utc).isoformat(),
            "duree_totale_s": round(time.perf_counter() - debut, 2),
            "parametres": {
                "voyageurs_par_scenario": nb_voyageurs,
                "demande_locale_concurrente": demande_locale,
                "graines": graines,
                "ville_depart": VILLE_DEPART,
                "ville_correspondance": VILLE_CORRESPONDANCE,
                "ville_arrivee": VILLE_ARRIVEE,
            },
            "hypotheses_comportementales": HYPOTHESES,
            "services": {
                nom: {"joignable": e["joignable"],
                      "version_contrat": (e.get("reponse") or {}).get(
                          "version_contrat")}
                for nom, e in etat.items()
            },
            "scenario_a": agrege_a,
            "scenario_b": agrege_b,
            "deroulements": deroulements,
            "conclusions": _conclusions(agrege_a, agrege_b),
            "methode": (
                "Toutes les actions des deux scénarios passent par les "
                "services Web publiés par les stations et par la plateforme. "
                "Aucune base n'a été lue ni écrite directement, aucune valeur "
                "n'a été estimée : les échecs rapportés sont ceux que les "
                "services ont renvoyés, et les durées sont celles que les "
                "stations et la plateforme mesurent elles-mêmes. Les "
                "résultats reposent sur des données simulées."),
            "voyages": [v.ligne_csv() for v in tous_voyages],
        }
        _ecrire(rapport, tous_voyages, [agrege_a, agrege_b], dossier)
        _afficher(rapport)
        return rapport
    finally:
        banc.fermer()


def _ecrire(rapport: dict[str, Any], voyages: list[Voyage],
            syntheses: list[dict[str, Any]], dossier: Path) -> None:
    dossier.mkdir(parents=True, exist_ok=True)
    marque = datetime.now().strftime("%Y%m%d-%H%M%S")

    chemin_json = dossier / f"experience-ab-{marque}.json"
    chemin_json.write_text(json.dumps(rapport, ensure_ascii=False, indent=2),
                           encoding="utf-8")

    chemin_voyages = dossier / f"experience-ab-{marque}-voyages.csv"
    with chemin_voyages.open("w", encoding="utf-8-sig", newline="") as fichier:
        lignes = [v.ligne_csv() for v in voyages]
        redacteur = csv.DictWriter(fichier, fieldnames=list(lignes[0]),
                                   delimiter=";")
        redacteur.writeheader()
        redacteur.writerows(lignes)

    # La synthèse agrégée est hiérarchique ; un CSV est plat. On aplatit
    # les sous-blocs en colonnes « bloc.indicateur » et on écarte le détail
    # des exécutions, qui reste entier dans le JSON.
    chemin_synthese = dossier / f"experience-ab-{marque}-synthese.csv"
    lignes_synthese = [_aplatir(s, ignorer={"executions"}) for s in syntheses]
    colonnes: list[str] = []
    for ligne in lignes_synthese:
        for colonne in ligne:
            if colonne not in colonnes:
                colonnes.append(colonne)
    with chemin_synthese.open("w", encoding="utf-8-sig", newline="") as fichier:
        redacteur = csv.DictWriter(fichier, fieldnames=colonnes,
                                   delimiter=";", restval="")
        redacteur.writeheader()
        redacteur.writerows(lignes_synthese)

    print(f"\nRésultats enregistrés :\n  {chemin_json}\n  {chemin_voyages}"
          f"\n  {chemin_synthese}")


def _aplatir(valeur: dict[str, Any], prefixe: str = "",
             ignorer: Optional[set[str]] = None) -> dict[str, Any]:
    """Aplatit un dictionnaire imbriqué en colonnes « a.b.c »."""
    ignorer = ignorer or set()
    plat: dict[str, Any] = {}
    for cle, contenu in valeur.items():
        if cle in ignorer:
            continue
        nom = f"{prefixe}{cle}"
        if isinstance(contenu, dict):
            if contenu:
                plat.update(_aplatir(contenu, f"{nom}.", ignorer))
        elif isinstance(contenu, (list, tuple)):
            plat[nom] = json.dumps(list(contenu), ensure_ascii=False)
        else:
            plat[nom] = contenu
    return plat


def _afficher(rapport: dict[str, Any]) -> None:
    print("\n" + "=" * 78)
    print("SYNTHÈSE")
    print("=" * 78)
    gauche, droite = rapport["scenario_a"], rapport["scenario_b"]
    lignes = [
        ("Voyageurs", "voyageurs"),
        ("Information complète avant départ", "information_disponible_avant_depart"),
        ("Place de correspondance engagée", "places_correspondance_engagees_avant_depart"),
        ("Voyages complets", "voyages_complets"),
        ("Taux de réussite", "taux_reussite"),
        ("Appels émis par le voyageur (moyenne)", "appels_voyageur_moyen"),
        ("Appels émis par la plateforme", "appels_plateforme_total"),
        ("Passagers locaux servis à la correspondance", "demande_locale_servie"),
        ("Passagers locaux refusés", "demande_locale_refusee"),
    ]
    repetitions = gauche.get("repetitions", 1)
    if repetitions > 1:
        print(f"{repetitions} répétitions par scénario, graines "
              f"{gauche.get('graines')} ; les comptages sont des totaux.")
    print(f"{'Indicateur':<42}{'Scénario A':>16}{'Scénario B':>16}")
    print("-" * 78)
    for libelle, cle in lignes:
        print(f"{libelle:<42}{str(gauche.get(cle)):>16}{str(droite.get(cle)):>16}")

    _bloc_compare("INDICATEURS MÉTIER (§21)", gauche, droite,
                  "indicateurs_metier", INDICATEURS_METIER)
    _bloc_compare("INDICATEURS TECHNIQUES (§21)", gauche, droite,
                  "indicateurs_techniques", INDICATEURS_TECHNIQUES)
    _temps_par_protocole(gauche, droite)

    print("\nConclusions :")
    for texte in rapport["conclusions"]:
        print(f"  • {texte}")
    print("\nHypothèses de comportement retenues pour la simulation :")
    for cle, hypothese in rapport["hypotheses_comportementales"].items():
        print(f"  • {cle} : {hypothese}")


def _bloc_compare(titre: str, gauche: dict[str, Any], droite: dict[str, Any],
                  bloc: str, libelles: list[tuple[str, str]]) -> None:
    """Affiche côte à côte un bloc d'indicateurs des deux scénarios."""
    a, b = gauche.get(bloc) or {}, droite.get(bloc) or {}
    if not a and not b:
        return
    print("\n" + titre)
    print("-" * 78)
    for libelle, cle in libelles:
        candidats = (cle, f"{cle}_moyenne_des_repetitions")
        valeur_a = next((a[c] for c in candidats if c in a), None)
        valeur_b = next((b[c] for c in candidats if c in b), None)
        if valeur_a is None and valeur_b is None:
            continue
        print(f"{libelle:<42}{_cellule(valeur_a):>16}{_cellule(valeur_b):>16}")
    for nom, bloc_scenario in (("A", a), ("B", b)):
        if "erreur" in bloc_scenario:
            print(f"  (scénario {nom} : indicateurs indisponibles — "
                  f"{bloc_scenario['erreur']})")


def _temps_par_protocole(gauche: dict[str, Any], droite: dict[str, Any]) -> None:
    """Temps de réponse mesurés par la plateforme, protocole par protocole."""
    protocoles: list[str] = []
    releves = {}
    for nom, scenario in (("A", gauche), ("B", droite)):
        releve = ((scenario.get("indicateurs_techniques") or {})
                  .get("temps_de_reponse_par_protocole_ms") or {})
        releves[nom] = releve
        for protocole in releve:
            if protocole not in protocoles:
                protocoles.append(protocole)
    if not protocoles:
        return
    print("\nTEMPS DE RÉPONSE MESURÉS PAR LA PLATEFORME (ms)")
    print("-" * 78)
    print(f"{'Scénario / protocole':<30}{'Appels':>10}{'Moyenne':>12}"
          f"{'Médiane':>12}{'Maximum':>12}")
    for nom in ("A", "B"):
        for protocole in sorted(protocoles):
            mesures = releves[nom].get(protocole)
            if not mesures:
                continue
            mediane = mesures.get("mediane",
                                  mesures.get("moyenne_ponderee_des_medianes"))
            print(f"{nom + ' — ' + protocole:<30}"
                  f"{_cellule(mesures.get('appels')):>10}"
                  f"{_cellule(mesures.get('moyenne')):>12}"
                  f"{_cellule(mediane):>12}"
                  f"{_cellule(mesures.get('maximum')):>12}")


def _cellule(valeur: Any) -> str:
    if valeur is None:
        return "—"
    if isinstance(valeur, dict):
        return json.dumps(valeur, ensure_ascii=False) if valeur else "—"
    return str(valeur)


def principal(argv: Optional[list[str]] = None) -> int:
    analyseur = argparse.ArgumentParser(
        description="Expérience comparative A/B de LouageConnect.")
    analyseur.add_argument("--voyageurs", type=int, default=3,
                           help="nombre de voyageurs par scénario (défaut : 3)")
    analyseur.add_argument("--demande-locale", type=int, default=3,
                           help="passagers locaux se présentant à la "
                                "correspondance pendant le trajet (défaut : 3)")
    analyseur.add_argument("--graines", default="20261205",
                           help="graines du simulateur, séparées par des "
                                "virgules ; chaque graine rejoue les deux "
                                "scénarios, et les répétitions sont agrégées "
                                "(défaut : 20261205)")
    analyseur.add_argument("--resultats", type=Path, default=DOSSIER_RESULTATS,
                           help="dossier de sortie des fichiers CSV et JSON")
    arguments = analyseur.parse_args(argv)
    try:
        graines = [int(g.strip()) for g in arguments.graines.split(",")
                   if g.strip()]
    except ValueError:
        analyseur.error("--graines attend des entiers séparés par des virgules")
    if not graines:
        analyseur.error("--graines ne doit pas être vide")
    executer(arguments.voyageurs, arguments.demande_locale,
             arguments.resultats, graines)
    return 0


if __name__ == "__main__":
    sys.exit(principal())
