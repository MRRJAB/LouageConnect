# -*- coding: utf-8 -*-
"""Réception des événements des stations (webhooks).

Les stations publient leurs événements métier (place réservée, louage presque
complet, départ, arrivée, expiration…) en appelant un point d'entrée HTTP de
la plateforme. Chaque station possède une file de sortie persistante : un
événement non livré est réémis plus tard, avec le même identifiant.

Conséquence obligatoire : la livraison est **au moins une fois**, jamais
exactement une fois. La plateforme doit donc dédoublonner, et c'est ce que
fait :func:`recevoir` — l'identifiant d'événement est la clé primaire de la
table de réception, un doublon est reconnu et ignoré sans effet de bord.

Un événement reçu est ensuite traduit en notification pour le voyageur, et
peut faire avancer le suivi d'une place.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Optional

from app.core import clock, db
from app.core.errors import RequeteInvalide
from app.repositories import workflows as depot
from app.services import notifications

LOGGER = logging.getLogger("louageconnect.evenements")

#: Traduction des types d'événements des stations en notifications.
#: Les clés sont les types publiés par les deux stations ; un type inconnu est
#: conservé tel quel, sans notification, plutôt que rejeté : une station peut
#: enrichir son contrat sans casser la plateforme.
NOTIFICATIONS = {
    "RESERVATION_CREEE": ("PLACE_BIENTOT_EXPIREE",
                          "Place bloquée, en attente de confirmation"),
    "RESERVATION_CONFIRMEE": ("VOYAGE_CONFIRME", "Place confirmée"),
    "RESERVATION_ANNULEE": ("VOYAGE_ANNULE", "Place annulée"),
    "RESERVATION_EXPIREE": ("PLACE_EXPIREE", "Place expirée"),
    "RESERVATION_UTILISEE": ("DEPART_EFFECTUE", "Place utilisée"),
    "CHECKIN_EFFECTUE": ("DEPART_IMMINENT", "Présence enregistrée"),
    "LOUAGE_PRESQUE_COMPLET": ("LOUAGE_PRESQUE_COMPLET",
                               "Le véhicule est presque complet"),
    "LOUAGE_COMPLET": ("LOUAGE_PRESQUE_COMPLET", "Le véhicule est complet"),
    "LOUAGE_PRET_A_PARTIR": ("LOUAGE_PRET_A_PARTIR",
                             "Le véhicule est prêt à partir"),
    "LOUAGE_PARTI": ("DEPART_EFFECTUE", "Le véhicule est parti"),
    "LOUAGE_ARRIVE": ("ARRIVEE_EFFECTUEE", "Le véhicule est arrivé"),
    "LOUAGE_INDISPONIBLE": ("STATION_INDISPONIBLE",
                            "Véhicule déclaré indisponible"),
    "PLACE_LIBEREE": ("NOUVELLE_PLACE_DISPONIBLE", "Une place s'est libérée"),
}

#: États de réservation que les événements peuvent annoncer.
ETATS_RESERVATION_EVENEMENT = {
    "RESERVATION_CREEE": "TEMPORAIRE",
    "RESERVATION_CONFIRMEE": "CONFIRMEE",
    "RESERVATION_ANNULEE": "ANNULEE",
    "RESERVATION_EXPIREE": "EXPIREE",
    "RESERVATION_UTILISEE": "UTILISEE",
    "CHECKIN_EFFECTUE": "CHECK_IN_EFFECTUE",
}


def recevoir(station_id: str, event_id: str, type_evenement: str,
             payload: dict[str, Any],
             correlation_id: Optional[str] = None) -> dict[str, Any]:
    """Enregistre un événement reçu d'une station, en dédoublonnant.

    Retourne ``{"accepte": False, "doublon": True}`` si l'événement avait déjà
    été reçu : la station peut réémettre sans crainte.
    """
    if not event_id:
        raise RequeteInvalide(
            "En-tête d'identifiant d'événement manquant : le dédoublonnage "
            "est impossible sans lui.")
    if not type_evenement:
        raise RequeteInvalide("Type d'événement manquant.")

    existant = db.lire_un(
        "SELECT event_id, recu_le FROM evenements_recus WHERE event_id = ?",
        (event_id,))
    if existant is not None:
        db.ecrire("UPDATE evenements_recus SET rejoue = rejoue + 1 "
                  "WHERE event_id = ?", (event_id,))
        LOGGER.info("Événement %s de %s déjà reçu : ignoré (doublon)",
                    event_id, station_id)
        return {"accepte": False, "doublon": True, "event_id": event_id,
                "recu_le": existant["recu_le"]}

    maintenant = clock.iso()
    db.ecrire(
        """
        INSERT INTO evenements_recus
            (event_id, station_id, type, correlation_id, payload_json, recu_le)
        VALUES (?,?,?,?,?,?)
        """,
        (event_id, station_id, type_evenement, correlation_id,
         json.dumps(payload or {}, ensure_ascii=False), maintenant))

    traitement = _traiter(station_id, type_evenement, payload or {},
                          correlation_id)
    db.ecrire("UPDATE evenements_recus SET traite_le = ? WHERE event_id = ?",
              (clock.iso(), event_id))
    return {"accepte": True, "doublon": False, "event_id": event_id,
            "recu_le": maintenant, **traitement}


def _traiter(station_id: str, type_evenement: str, payload: dict[str, Any],
             correlation_id: Optional[str]) -> dict[str, Any]:
    """Met à jour le suivi et prévient le voyageur, si l'événement le concerne."""
    code = payload.get("code") or payload.get("code_reservation")
    suivie = depot.reservation_suivie(code) if code else None

    nouvel_etat = ETATS_RESERVATION_EVENEMENT.get(type_evenement)
    if suivie and nouvel_etat:
        depot.majorer_etat_reservation(code, nouvel_etat,
                                       payload.get("expire_le"))

    traduction = NOTIFICATIONS.get(type_evenement)
    if traduction is None:
        LOGGER.debug("Type d'événement non traduit : %s", type_evenement)
        return {"notifie": False, "suivi_mis_a_jour": bool(suivie and nouvel_etat)}

    type_notification, titre = traduction
    # Un événement qui ne concerne aucune place suivie par la plateforme
    # intéresse quand même le tableau de bord, mais pas un voyageur précis.
    concerne_un_voyage = bool(suivie)
    destinataire = "*"
    message = _message(station_id, type_evenement, payload, suivie)
    notifications.publier(
        destinataire=destinataire,
        type_notification=type_notification,
        titre=titre,
        message=message,
        payload={"station_id": station_id, "evenement": type_evenement,
                 **payload},
        correlation_id=correlation_id)
    return {"notifie": True, "concerne_un_voyage": concerne_un_voyage,
            "suivi_mis_a_jour": bool(suivie and nouvel_etat)}


def _message(station_id: str, type_evenement: str, payload: dict[str, Any],
             suivie: Optional[dict[str, Any]]) -> str:
    details = []
    if payload.get("code"):
        details.append(f"réservation {payload['code']}")
    if payload.get("louage_id"):
        details.append(f"louage {payload['louage_id']}")
    if payload.get("destination"):
        details.append(f"vers {payload['destination']}")
    if suivie and suivie.get("workflow_id"):
        details.append(f"voyage {suivie['workflow_id']}")
    suffixe = f" ({', '.join(details)})" if details else ""
    return f"Station de {station_id} : {type_evenement}{suffixe}."


# --------------------------------------------------------------------------- #
# Consultation
# --------------------------------------------------------------------------- #
def lister(limite: int = 100, station_id: Optional[str] = None,
           type_evenement: Optional[str] = None) -> list[dict[str, Any]]:
    conditions: list[str] = []
    parametres: list[Any] = []
    if station_id:
        conditions.append("station_id = ?")
        parametres.append(station_id)
    if type_evenement:
        conditions.append("type = ?")
        parametres.append(type_evenement)
    where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    parametres.append(limite)
    lignes = db.lire_tous(
        f"SELECT * FROM evenements_recus{where} ORDER BY recu_le DESC LIMIT ?",
        parametres)
    return [
        {
            "event_id": ligne["event_id"],
            "station_id": ligne["station_id"],
            "type": ligne["type"],
            "correlation_id": ligne["correlation_id"],
            "payload": json.loads(ligne["payload_json"] or "{}"),
            "recu_le": ligne["recu_le"],
            "traite_le": ligne["traite_le"],
            "livraisons_supplementaires": int(ligne["rejoue"]),
        }
        for ligne in lignes
    ]


def statistiques() -> dict[str, Any]:
    """Indicateurs de réception, dont le nombre de doublons effectivement reçus."""
    total = db.lire_un("SELECT COUNT(*) AS n FROM evenements_recus")
    doublons = db.lire_un(
        "SELECT COALESCE(SUM(rejoue), 0) AS n FROM evenements_recus")
    par_station = db.lire_tous(
        "SELECT station_id, COUNT(*) AS n FROM evenements_recus "
        "GROUP BY station_id")
    par_type = db.lire_tous(
        "SELECT type, COUNT(*) AS n FROM evenements_recus GROUP BY type "
        "ORDER BY n DESC")
    non_traites = db.lire_un(
        "SELECT COUNT(*) AS n FROM evenements_recus WHERE traite_le IS NULL")
    return {
        "evenements_recus": int(total["n"]) if total else 0,
        "livraisons_dupliquees_ignorees": int(doublons["n"]) if doublons else 0,
        "non_traites": int(non_traites["n"]) if non_traites else 0,
        "par_station": {l["station_id"]: int(l["n"]) for l in par_station},
        "par_type": {l["type"]: int(l["n"]) for l in par_type},
        "garantie_livraison": ("au moins une fois ; dédoublonnage par "
                               "identifiant d'événement côté plateforme"),
    }
