# -*- coding: utf-8 -*-
"""Diffusion temps réel vers les navigateurs (WebSocket).

Deux canaux distincts :

* ``voyageur`` — notifications métier destinées aux voyageurs ;
* ``technique`` — appels de services Web observés, pour le tableau de bord
  de supervision.

Les notifications sont persistées **avant** d'être diffusées (voir
:mod:`app.services.notifications`). La diffusion est donc un confort : un
client déconnecté rattrape ce qu'il a manqué en demandant les notifications
postérieures au dernier identifiant reçu. C'est ce qui rend la reconnexion
sans perte, sans que la plateforme ait à mémoriser l'état de chaque client.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from fastapi import WebSocket

from app.core import clock, journal
from app.services import notifications

LOGGER = logging.getLogger("louageconnect.diffusion")

CANAL_VOYAGEUR = "voyageur"
CANAL_TECHNIQUE = "technique"
CANAUX = (CANAL_VOYAGEUR, CANAL_TECHNIQUE)


class Diffuseur:
    """Registre des connexions ouvertes, par canal."""

    def __init__(self) -> None:
        self._connexions: dict[str, set[WebSocket]] = {c: set() for c in CANAUX}
        self._verrou = asyncio.Lock()
        self._boucle: Optional[asyncio.AbstractEventLoop] = None
        self._branche = False
        self.messages_diffuses = 0

    # ------------------------------------------------------------------ #
    # Connexions
    # ------------------------------------------------------------------ #
    async def connecter(self, canal: str, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._verrou:
            self._connexions.setdefault(canal, set()).add(websocket)
        LOGGER.info("Connexion temps réel sur le canal %s (%d client(s))",
                    canal, len(self._connexions[canal]))

    async def deconnecter(self, canal: str, websocket: WebSocket) -> None:
        async with self._verrou:
            self._connexions.get(canal, set()).discard(websocket)

    def nb_connexions(self, canal: Optional[str] = None) -> int:
        if canal:
            return len(self._connexions.get(canal, ()))
        return sum(len(c) for c in self._connexions.values())

    # ------------------------------------------------------------------ #
    # Diffusion
    # ------------------------------------------------------------------ #
    async def diffuser(self, canal: str, message: dict[str, Any]) -> int:
        """Envoie un message à tous les clients d'un canal."""
        async with self._verrou:
            clients = list(self._connexions.get(canal, ()))
        envoyes = 0
        morts: list[WebSocket] = []
        for client in clients:
            try:
                await client.send_json(message)
                envoyes += 1
            except Exception:
                morts.append(client)
        if morts:
            async with self._verrou:
                for client in morts:
                    self._connexions.get(canal, set()).discard(client)
        self.messages_diffuses += envoyes
        return envoyes

    def diffuser_depuis_thread(self, canal: str,
                              message: dict[str, Any]) -> None:
        """Diffuse depuis un thread non asynchrone.

        Les notifications sont publiées par du code synchrone (orchestrateur,
        tâches de fond) ; la diffusion doit donc être renvoyée vers la boucle
        d'événements du serveur.
        """
        boucle = self._boucle
        if boucle is None or boucle.is_closed():
            return
        try:
            asyncio.run_coroutine_threadsafe(
                self.diffuser(canal, message), boucle)
        except RuntimeError as erreur:  # pragma: no cover
            LOGGER.debug("Diffusion impossible : %s", erreur)

    # ------------------------------------------------------------------ #
    # Branchement sur les sources
    # ------------------------------------------------------------------ #
    def demarrer(self, boucle: asyncio.AbstractEventLoop) -> None:
        """Branche le diffuseur sur les notifications et le journal technique."""
        self._boucle = boucle
        if self._branche:
            return

        def sur_notification(notification: dict[str, Any]) -> None:
            self.diffuser_depuis_thread(CANAL_VOYAGEUR, {
                "canal": CANAL_VOYAGEUR,
                "type": "NOTIFICATION",
                "horodatage": clock.iso(),
                "donnees": notification,
            })

        def sur_appel(appel: journal.AppelServiceWeb) -> None:
            self.diffuser_depuis_thread(CANAL_TECHNIQUE, {
                "canal": CANAL_TECHNIQUE,
                "type": "APPEL_SERVICE_WEB",
                "horodatage": clock.iso(),
                "donnees": appel.dict(avec_corps=False),
            })

        notifications.abonner(sur_notification)
        journal.abonner(sur_appel)
        self._branche = True
        LOGGER.info("Diffusion temps réel branchée sur les notifications et "
                    "le journal technique")

    def etat(self) -> dict[str, Any]:
        return {
            "canaux": {canal: len(clients)
                       for canal, clients in self._connexions.items()},
            "connexions": self.nb_connexions(),
            "messages_diffuses": self.messages_diffuses,
            "branche": self._branche,
        }


#: Diffuseur unique du processus.
DIFFUSEUR = Diffuseur()
