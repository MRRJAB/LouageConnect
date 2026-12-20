# -*- coding: utf-8 -*-
"""Réception des événements des stations et diffusion temps réel.

Deux sens de circulation, volontairement distincts :

* **station → plateforme** par Webhook HTTP (``POST /webhooks/stations``).
  Les stations émettent depuis leur propre file d'attente persistante, avec
  réémission : la livraison est « au moins une fois », donc le récepteur
  dédoublonne sur ``X-Event-Id``. Il répond toujours vite, car une station
  bloquée par la plateforme contredirait son autonomie.
* **plateforme → navigateur** par WebSocket. La notification est persistée
  avant d'être diffusée : un client qui se reconnecte rattrape ce qu'il a
  manqué avec ``/notifications/manquees``, sans que la plateforme garde l'état
  de chaque client.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, Query, Request, WebSocket, WebSocketDisconnect

from app.api.deps import Appelant, station_requise, voyageur_requis
from app.core import clock
from app.core.errors import RequeteInvalide
from app.services import diffusion, evenements, notifications

LOGGER = logging.getLogger("louageconnect.webhooks")

routeur = APIRouter(tags=["Événements et temps réel"])


# --------------------------------------------------------------------------- #
# Webhooks entrants
# --------------------------------------------------------------------------- #
@routeur.post("/webhooks/stations",
              summary="Recevoir un événement d'une station partenaire",
              responses={
                  200: {"description": "Événement accepté, ou doublon ignoré."},
                  401: {"description": "Clé de webhook absente ou invalide."},
              })
async def recevoir_evenement(
    requete: Request,
    station: Appelant = Depends(station_requise),
    x_event_id: Optional[str] = Header(default=None),
    x_correlation_id: Optional[str] = Header(default=None),
) -> dict[str, Any]:
    """Point d'entrée des webhooks des stations.

    La réponse est ``200`` même pour un doublon : la station a bien livré son
    événement et peut le marquer comme transmis. Un ``4xx`` la ferait
    réessayer indéfiniment pour rien.
    """
    brut = await requete.body()
    try:
        enveloppe = json.loads(brut.decode("utf-8")) if brut else {}
    except (UnicodeDecodeError, json.JSONDecodeError) as erreur:
        raise RequeteInvalide(
            f"Corps d'événement illisible : {erreur}") from erreur
    if not isinstance(enveloppe, dict):
        raise RequeteInvalide("L'enveloppe d'événement doit être un objet JSON.")

    # L'en-tête prime sur le corps : c'est elle qui engage le dédoublonnage.
    event_id = x_event_id or enveloppe.get("event_id")
    type_evenement = enveloppe.get("type")
    correlation_id = (x_correlation_id or enveloppe.get("correlation_id")
                      or None)
    donnees = enveloppe.get("donnees")
    if not isinstance(donnees, dict):
        donnees = {}

    resultat = evenements.recevoir(
        station_id=station.identite, event_id=event_id or "",
        type_evenement=type_evenement or "", payload=donnees,
        correlation_id=correlation_id)

    await diffusion.DIFFUSEUR.diffuser(diffusion.CANAL_TECHNIQUE, {
        "canal": diffusion.CANAL_TECHNIQUE,
        "type": "EVENEMENT_STATION",
        "horodatage": clock.iso(),
        "donnees": {
            "station_id": station.identite,
            "event_id": event_id,
            "type_evenement": type_evenement,
            "correlation_id": correlation_id,
            "doublon": resultat.get("doublon", False),
            "protocole": enveloppe.get("protocole"),
        },
    })
    return {"recu": True, **resultat}


# --------------------------------------------------------------------------- #
# Rattrapage des notifications manquées
# --------------------------------------------------------------------------- #
@routeur.get("/notifications/manquees",
             summary="Notifications émises depuis un identifiant donné")
def manquees(dernier_id: int = Query(default=0, ge=0),
             limite: int = Query(default=100, ge=1, le=500),
             appelant: Appelant = Depends(voyageur_requis)) -> dict[str, Any]:
    """Comble le trou laissé par une coupure WebSocket.

    Le client mémorise le dernier identifiant reçu et le présente en se
    reconnectant ; la file persistée fait le reste.
    """
    destinataire = str(appelant.voyageur_id or "*")
    manquantes = notifications.manquees(destinataire=destinataire,
                                        dernier_id=dernier_id, limite=limite)
    return {
        "destinataire": destinataire,
        "depuis_id": dernier_id,
        "dernier_id": notifications.dernier_identifiant(),
        "nb_manquees": len(manquantes),
        "notifications": manquantes,
    }


# --------------------------------------------------------------------------- #
# Canaux WebSocket
# --------------------------------------------------------------------------- #
async def _servir(canal: str, websocket: WebSocket) -> None:
    """Sert un canal : accueil, puis maintien de la connexion ouverte.

    Le client n'a rien à envoyer ; les messages reçus servent seulement à
    détecter la fermeture et à répondre à un « ping » applicatif.
    """
    await diffusion.DIFFUSEUR.connecter(canal, websocket)
    try:
        await websocket.send_json({
            "canal": canal,
            "type": "BIENVENUE",
            "horodatage": clock.iso(),
            "donnees": {
                "dernier_id_notification": notifications.dernier_identifiant(),
                "rattrapage": "/notifications/manquees?dernier_id=<id>",
                "connexions": diffusion.DIFFUSEUR.nb_connexions(canal),
            },
        })
        while True:
            message = await websocket.receive_text()
            if message.strip().lower() in ("ping", '"ping"'):
                await websocket.send_json({"canal": canal, "type": "PONG",
                                           "horodatage": clock.iso()})
    except WebSocketDisconnect:
        LOGGER.info("Client temps réel déconnecté du canal %s", canal)
    except Exception as erreur:  # pragma: no cover - robustesse réseau
        LOGGER.warning("Canal %s interrompu : %s", canal, erreur)
    finally:
        await diffusion.DIFFUSEUR.deconnecter(canal, websocket)


@routeur.websocket("/ws/voyageur")
async def canal_voyageur(websocket: WebSocket) -> None:
    """Notifications métier destinées aux voyageurs."""
    await _servir(diffusion.CANAL_VOYAGEUR, websocket)


@routeur.websocket("/ws/technique")
async def canal_technique(websocket: WebSocket) -> None:
    """Appels de services Web observés, pour le tableau de bord technique."""
    await _servir(diffusion.CANAL_TECHNIQUE, websocket)
