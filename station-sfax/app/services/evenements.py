# -*- coding: utf-8 -*-
"""File d'attente sortante d'événements métier (pattern « transactional outbox »).

Les événements sont écrits dans la même transaction que le changement métier
qui les produit : aucun événement ne peut exister sans son fait métier, et
réciproquement. Un tâche de fond les transmet ensuite par Webhook HTTP à
LouageConnect, avec identifiant unique (déduplication côté récepteur),
tentatives limitées et report exponentiel.

Si LouageConnect est arrêté, les événements s'accumulent et la station continue
de fonctionner normalement : l'autonomie des services est préservée.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import uuid
from typing import Any, Optional

import httpx

from app.core import clock
from app.core.config import parametres
from app.core.db import lire_tous, transaction

_journal: list[dict[str, Any]] = []
MAX_JOURNAL = 300


def publier(
    conn: sqlite3.Connection,
    type_evenement: str,
    payload: dict[str, Any],
    correlation_id: Optional[str] = None,
) -> str:
    """Enregistre un événement dans l'outbox (dans la transaction courante)."""
    event_id = str(uuid.uuid4())
    enveloppe = {
        "event_id": event_id,
        "type": type_evenement,
        "station_id": parametres.station_id,
        "protocole": "REST",
        "horodatage": clock.iso(),
        "correlation_id": correlation_id,
        "donnees": payload,
    }
    conn.execute(
        """
        INSERT INTO evenements (event_id, type, payload, correlation_id, cree_le)
        VALUES (?,?,?,?,?)
        """,
        (event_id, type_evenement, json.dumps(enveloppe, ensure_ascii=False),
         correlation_id, clock.iso()),
    )
    _journal.insert(0, enveloppe)
    del _journal[MAX_JOURNAL:]
    return event_id


def journal_local(limite: int = 50) -> list[dict[str, Any]]:
    return _journal[:limite]


def en_attente(limite: int = 50) -> list[sqlite3.Row]:
    return lire_tous(
        """
        SELECT * FROM evenements
        WHERE envoye = 0 AND tentatives < ?
        ORDER BY id LIMIT ?
        """,
        (parametres.webhook_tentatives_max, limite),
    )


def nb_en_attente() -> int:
    lignes = lire_tous("SELECT COUNT(*) AS n FROM evenements WHERE envoye = 0")
    return int(lignes[0]["n"]) if lignes else 0


async def _transmettre(client: httpx.AsyncClient, ligne: sqlite3.Row) -> None:
    try:
        reponse = await client.post(
            parametres.webhook_url,
            content=ligne["payload"].encode("utf-8"),
            headers={
                "Content-Type": "application/json; charset=utf-8",
                "X-API-Key": parametres.webhook_cle,
                "X-Event-Id": ligne["event_id"],
                "X-Station-Id": parametres.station_id,
                "X-Correlation-Id": ligne["correlation_id"] or "",
            },
            timeout=5.0,
        )
        succes = reponse.status_code < 400
        erreur = None if succes else f"HTTP {reponse.status_code}"
    except httpx.HTTPError as exc:
        succes = False
        erreur = type(exc).__name__

    with transaction() as conn:
        if succes:
            conn.execute(
                "UPDATE evenements SET envoye = 1, tentatives = tentatives + 1, "
                "derniere_tentative_le = ?, derniere_erreur = NULL WHERE id = ?",
                (clock.iso(), ligne["id"]),
            )
        else:
            conn.execute(
                "UPDATE evenements SET tentatives = tentatives + 1, "
                "derniere_tentative_le = ?, derniere_erreur = ? WHERE id = ?",
                (clock.iso(), erreur, ligne["id"]),
            )


async def boucle_transmission(arret: asyncio.Event) -> None:
    """Tâche de fond : transmission des événements en attente."""
    if not parametres.webhook_actif:
        return
    async with httpx.AsyncClient() as client:
        echecs_consecutifs = 0
        while not arret.is_set():
            try:
                lignes = en_attente()
                if lignes:
                    for ligne in lignes:
                        await _transmettre(client, ligne)
                    echecs_consecutifs = 0 if nb_en_attente() == 0 else echecs_consecutifs + 1
                else:
                    echecs_consecutifs = 0
            except Exception:  # la tâche de fond ne doit jamais tuer le serveur
                echecs_consecutifs += 1
            # report progressif quand LouageConnect est injoignable
            attente = parametres.webhook_intervalle_secondes * min(2 ** echecs_consecutifs, 16)
            try:
                await asyncio.wait_for(arret.wait(), timeout=attente)
            except asyncio.TimeoutError:
                pass


def rejouer(event_id: str) -> bool:
    """Replace un événement en file d'attente (test de doublon / resynchronisation)."""
    with transaction() as conn:
        curseur = conn.execute(
            "UPDATE evenements SET envoye = 0, tentatives = 0 WHERE event_id = ?",
            (event_id,),
        )
        return curseur.rowcount > 0


def rejouer_epuises() -> int:
    """Remet en file les événements dont les tentatives sont épuisées.

    Les tentatives sont bornées à dessein : la station ne martèle pas un
    destinataire en panne. Une fois la panne levée, relancer ces livraisons
    est un geste d'exploitation explicite.
    """
    with transaction() as conn:
        curseur = conn.execute(
            "UPDATE evenements SET tentatives = 0 "
            "WHERE envoye = 0 AND tentatives >= ?",
            (parametres.webhook_tentatives_max,),
        )
        return curseur.rowcount
