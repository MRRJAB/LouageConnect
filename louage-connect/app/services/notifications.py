# -*- coding: utf-8 -*-
"""Notifications destinées aux voyageurs.

Une notification est d'abord **persistée**, puis diffusée aux abonnés
connectés. L'ordre importe : un voyageur momentanément déconnecté retrouve
ses notifications à la reconnexion, car elles ont été écrites avant d'être
diffusées.

Les abonnés sont enregistrés par les transports temps réel (WebSocket). Ce
module ne connaît pas le transport : il publie, et les abonnés diffusent.
"""
from __future__ import annotations

import json
import logging
import threading
from typing import Any, Callable, Optional

from app.core import clock, db

LOGGER = logging.getLogger("louageconnect.notifications")

#: Destinataire fictif désignant « tous les voyageurs ».
TOUS = "*"

#: Types de notification émis par la plateforme.
TYPES = (
    "VOYAGE_CONFIRME",
    "VOYAGE_ECHOUE",
    "VOYAGE_ANNULE",
    "PLACE_BIENTOT_EXPIREE",
    "PLACE_EXPIREE",
    "LOUAGE_PRESQUE_COMPLET",
    "LOUAGE_PRET_A_PARTIR",
    "DEPART_IMMINENT",
    "DEPART_EFFECTUE",
    "ARRIVEE_EFFECTUEE",
    "NOUVELLE_PLACE_DISPONIBLE",
    "STATION_INDISPONIBLE",
)

_verrou = threading.Lock()
_abonnes: list[Callable[[dict[str, Any]], None]] = []


def abonner(rappel: Callable[[dict[str, Any]], None]) -> None:
    """Enregistre un diffuseur (par exemple le gestionnaire WebSocket)."""
    with _verrou:
        _abonnes.append(rappel)


def desabonner(rappel: Callable[[dict[str, Any]], None]) -> None:
    with _verrou:
        if rappel in _abonnes:
            _abonnes.remove(rappel)


def publier(destinataire: str, type_notification: str, titre: str,
            message: str, payload: Optional[dict[str, Any]] = None,
            canal: str = "VOYAGEUR",
            correlation_id: Optional[str] = None) -> dict[str, Any]:
    """Écrit une notification puis la diffuse aux abonnés connectés."""
    maintenant = clock.iso()
    identifiant = db.ecrire(
        """
        INSERT INTO notifications
            (destinataire, canal, type, titre, message, payload_json,
             correlation_id, cree_le)
        VALUES (?,?,?,?,?,?,?,?)
        """,
        (destinataire or TOUS, canal, type_notification, titre, message,
         json.dumps(payload or {}, ensure_ascii=False), correlation_id,
         maintenant))

    notification = {
        "id": int(identifiant),
        "destinataire": destinataire or TOUS,
        "canal": canal,
        "type": type_notification,
        "titre": titre,
        "message": message,
        "payload": payload or {},
        "correlation_id": correlation_id,
        "cree_le": maintenant,
        "lu_le": None,
    }

    with _verrou:
        abonnes = list(_abonnes)
    for rappel in abonnes:
        try:
            rappel(notification)
        except Exception as erreur:  # un abonné fautif ne bloque rien
            LOGGER.debug("Diffusion impossible vers un abonné : %s", erreur)
    return notification


def lister(destinataire: Optional[str] = None, limite: int = 50,
           depuis_id: Optional[int] = None,
           non_lues_seulement: bool = False) -> list[dict[str, Any]]:
    """Notifications d'un destinataire, les plus récentes d'abord.

    ``depuis_id`` permet à un client qui se reconnecte de rattraper ce qu'il a
    manqué : il renvoie le dernier identifiant reçu et obtient la suite.
    """
    conditions: list[str] = []
    parametres: list[Any] = []
    if destinataire:
        conditions.append("(destinataire = ? OR destinataire = ?)")
        parametres.extend([destinataire, TOUS])
    if depuis_id is not None:
        conditions.append("id > ?")
        parametres.append(depuis_id)
    if non_lues_seulement:
        conditions.append("lu_le IS NULL")
    where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    parametres.append(limite)
    lignes = db.lire_tous(
        f"SELECT * FROM notifications{where} ORDER BY id DESC LIMIT ?",
        parametres)
    return [_depuis_ligne(ligne) for ligne in lignes]


def manquees(destinataire: str, dernier_id: int,
             limite: int = 100) -> list[dict[str, Any]]:
    """Notifications émises depuis ``dernier_id``, en ordre chronologique.

    Utilisée à la reconnexion d'un client temps réel : la file persistée
    comble le trou laissé par la coupure.
    """
    lignes = db.lire_tous(
        """
        SELECT * FROM notifications
         WHERE (destinataire = ? OR destinataire = ?) AND id > ?
         ORDER BY id ASC LIMIT ?
        """, (destinataire, TOUS, dernier_id, limite))
    return [_depuis_ligne(ligne) for ligne in lignes]


def marquer_lue(notification_id: int) -> bool:
    db.ecrire("UPDATE notifications SET lu_le = ? WHERE id = ? AND lu_le IS NULL",
              (clock.iso(), notification_id))
    ligne = db.lire_un("SELECT lu_le FROM notifications WHERE id = ?",
                       (notification_id,))
    return bool(ligne and ligne["lu_le"])


def marquer_toutes_lues(destinataire: str) -> int:
    avant = db.lire_un(
        "SELECT COUNT(*) AS n FROM notifications "
        "WHERE (destinataire = ? OR destinataire = ?) AND lu_le IS NULL",
        (destinataire, TOUS))
    db.ecrire(
        "UPDATE notifications SET lu_le = ? "
        "WHERE (destinataire = ? OR destinataire = ?) AND lu_le IS NULL",
        (clock.iso(), destinataire, TOUS))
    return int(avant["n"]) if avant else 0


def dernier_identifiant() -> int:
    ligne = db.lire_un("SELECT MAX(id) AS dernier FROM notifications")
    return int(ligne["dernier"]) if ligne and ligne["dernier"] else 0


def statistiques() -> dict[str, Any]:
    total = db.lire_un("SELECT COUNT(*) AS n FROM notifications")
    par_type = db.lire_tous(
        "SELECT type, COUNT(*) AS n FROM notifications GROUP BY type "
        "ORDER BY n DESC")
    non_lues = db.lire_un(
        "SELECT COUNT(*) AS n FROM notifications WHERE lu_le IS NULL")
    with _verrou:
        nb_abonnes = len(_abonnes)
    return {
        "notifications": int(total["n"]) if total else 0,
        "non_lues": int(non_lues["n"]) if non_lues else 0,
        "abonnes_connectes": nb_abonnes,
        "par_type": {ligne["type"]: int(ligne["n"]) for ligne in par_type},
    }


def _depuis_ligne(ligne: Any) -> dict[str, Any]:
    charge: dict[str, Any] = {}
    if ligne["payload_json"]:
        try:
            charge = json.loads(ligne["payload_json"])
        except ValueError:
            charge = {}
    return {
        "id": int(ligne["id"]),
        "destinataire": ligne["destinataire"],
        "canal": ligne["canal"],
        "type": ligne["type"],
        "titre": ligne["titre"],
        "message": ligne["message"],
        "payload": charge,
        "correlation_id": ligne["correlation_id"],
        "cree_le": ligne["cree_le"],
        "lu_le": ligne["lu_le"],
    }
