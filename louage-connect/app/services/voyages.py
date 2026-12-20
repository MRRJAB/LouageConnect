# -*- coding: utf-8 -*-
"""Suivi des voyages d'un voyageur.

La plateforme ne détient pas les places : elle détient des **références** et
va systématiquement demander leur état aux stations lorsqu'on lui demande la
vérité. Les états mémorisés ne servent qu'à retrouver rapidement les voyages
d'un voyageur et à afficher une liste.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from app.adaptateurs import fabrique
from app.core import clock
from app.core.errors import ErreurStation, RessourceIntrouvable
from app.modele import workflow as modele
from app.repositories import workflows as depot
from app.services import notifications

LOGGER = logging.getLogger("louageconnect.voyages")

#: Délai en dessous duquel une place temporaire est signalée comme pressante.
SEUIL_ALERTE_EXPIRATION_S = 120.0


def mes_voyages(voyageur_id: Optional[int] = None, limite: int = 30,
                etat: Optional[str] = None) -> dict[str, Any]:
    """Voyages d'un voyageur, du plus récent au plus ancien."""
    workflows = depot.lister(etat=etat, limite=limite,
                             voyageur_id=voyageur_id, avec_etapes=False)
    voyages = []
    for wf in workflows:
        places = depot.reservations_suivies(wf.id)
        voyages.append({
            "workflow_id": wf.id,
            "correlation_id": wf.correlation_id,
            "type": wf.type,
            "etat": wf.etat,
            "termine": wf.termine,
            "annulable": wf.annulable,
            "reussi": wf.reussi,
            "ville_depart": wf.ville_depart,
            "ville_arrivee": wf.ville_arrivee,
            "nom_passager": wf.nom_passager,
            "nb_places": wf.nb_places,
            "nb_segments": len(wf.itineraire.get("segments") or []),
            "tarif_total_dt": wf.resultat.get("tarif_total_dt"),
            "codes": [p["code"] for p in places],
            "stations": sorted({p["station_id"] for p in places}),
            "echec": (None if not wf.echec_code
                      else {"code": wf.echec_code, "message": wf.echec_message}),
            "compensation_etat": wf.compensation_etat,
            "cree_le": wf.cree_le,
            "maj_le": wf.maj_le,
        })
    return {"horodatage": clock.iso(), "nb_voyages": len(voyages),
            "voyages": voyages}


def detail(workflow_id: str, rafraichir: bool = True) -> dict[str, Any]:
    """Détail complet d'un voyage, places vérifiées auprès des stations."""
    from app.services import saga

    donnees = saga.etat_workflow(workflow_id, rafraichir=rafraichir)
    donnees["places"] = [_enrichir_place(place) for place in donnees["places"]]
    donnees["alertes"] = [
        {
            "code": place["code"],
            "message": (
                f"La place {place['code']} ({place['ville_depart']} → "
                f"{place['ville_arrivee']}) expire dans "
                f"{place['expire_dans_s']:.0f} s si elle n'est pas confirmée."),
        }
        for place in donnees["places"]
        if place.get("expire_dans_s") is not None
        and 0 < place["expire_dans_s"] <= SEUIL_ALERTE_EXPIRATION_S
        and place.get("etat_connu") == "TEMPORAIRE"
    ]
    return donnees


def _enrichir_place(place: dict[str, Any]) -> dict[str, Any]:
    """Ajoute le temps restant avant expiration, calculé sur l'horloge commune."""
    expire_le = place.get("expire_le")
    if not expire_le:
        return {**place, "expire_dans_s": None}
    echeance = clock.depuis_iso(expire_le)
    if echeance is None:
        return {**place, "expire_dans_s": None}
    restant = (echeance - clock.maintenant()).total_seconds()
    return {**place, "expire_dans_s": round(restant, 1),
            "expiree": restant <= 0}


def check_in(code: str, correlation_id: Optional[str] = None) -> dict[str, Any]:
    """Enregistre la présence du voyageur auprès de la station détentrice.

    Le check-in est une opération de la station : la plateforme la relaie et
    met à jour sa référence avec l'état que la station renvoie.
    """
    suivie = depot.reservation_suivie(code)
    if suivie is None:
        raise RessourceIntrouvable(
            f"La plateforme ne suit aucune réservation « {code} ».")
    adaptateur = fabrique.pour_station(suivie["station_id"])
    reservation = adaptateur.check_in(
        code, correlation_id=correlation_id or suivie.get("workflow_id"))
    depot.majorer_etat_reservation(reservation.code, reservation.etat)
    notifications.publier(
        destinataire="*", type_notification="DEPART_IMMINENT",
        titre=f"{reservation.ville_depart} → {reservation.destination}",
        message=(f"Présence enregistrée à la station de "
                 f"{suivie['station_id']} pour la réservation "
                 f"{reservation.code}."),
        payload={"code": reservation.code, "etat": reservation.etat,
                 "louage_id": reservation.louage_id},
        correlation_id=correlation_id)
    return {
        "code": reservation.code,
        "station_id": suivie["station_id"],
        "protocole": adaptateur.protocole,
        "etat": reservation.etat,
        "louage_id": reservation.louage_id,
        "checkin_le": reservation.checkin_le,
        "workflow_id": suivie.get("workflow_id"),
    }


def rafraichir_places(limite: int = 100,
                      correlation_id: Optional[str] = None) -> dict[str, Any]:
    """Réinterroge les stations sur les places encore actives.

    Tâche périodique : elle détecte les expirations et les annulations
    décidées côté station, et en informe le voyageur. La station reste
    l'autorité ; la plateforme ne fait que constater.
    """
    actives = [p for p in depot.reservations_suivies(limite=limite)
               if p["etat_connu"] in ("TEMPORAIRE", "CONFIRMEE")]
    changements: list[dict[str, Any]] = []
    echecs: dict[str, str] = {}
    for place in actives:
        adaptateur = fabrique.pour_station(place["station_id"])
        try:
            reservation = adaptateur.reservation(
                place["code"], correlation_id=correlation_id)
        except ErreurStation as erreur:
            echecs[place["station_id"]] = f"{erreur.cause} : {erreur.message}"
            continue
        if reservation.etat == place["etat_connu"]:
            continue
        depot.majorer_etat_reservation(reservation.code, reservation.etat,
                                       reservation.expire_le)
        changements.append({"code": reservation.code,
                            "avant": place["etat_connu"],
                            "apres": reservation.etat,
                            "station_id": place["station_id"]})
        if reservation.etat in ("EXPIREE", "ANNULEE"):
            notifications.publier(
                destinataire="*",
                type_notification=("PLACE_EXPIREE" if reservation.etat == "EXPIREE"
                                   else "VOYAGE_ANNULE"),
                titre=f"{reservation.ville_depart} → {reservation.destination}",
                message=(f"La réservation {reservation.code} est désormais "
                         f"« {reservation.etat} » selon la station de "
                         f"{place['station_id']}."),
                payload={"code": reservation.code, "etat": reservation.etat,
                         "workflow_id": place.get("workflow_id")})
    return {
        "horodatage": clock.iso(),
        "places_examinees": len(actives),
        "changements": changements,
        "stations_en_echec": echecs,
    }


def statistiques() -> dict[str, Any]:
    """Indicateurs de voyages, comptés sur les workflows réellement exécutés."""
    stats = depot.statistiques()
    par_etat = stats["par_etat"]
    total = stats["workflows"]
    confirmes = par_etat.get(modele.CONFIRME, 0)
    return {
        **stats,
        "taux_confirmation": round(confirmes / total, 4) if total else None,
        "composes": sum(1 for wf in depot.lister(limite=1000)
                        if wf.type == "COMPOSE"),
        "note": ("Comptages sur les workflows exécutés par cette plateforme ; "
                 "aucune extrapolation."),
    }
