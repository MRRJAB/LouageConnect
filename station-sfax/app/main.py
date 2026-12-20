# -*- coding: utf-8 -*-
"""Station de louage de Sfax — fournisseur de services Web REST.

Application autonome : elle fonctionne et reste pleinement utilisable même
lorsque la plateforme LouageConnect est arrêtée. Elle n'a aucune dépendance
vers le code de la station de Gafsa.

Démarrage :
    python -m uvicorn app.main:app --host 127.0.0.1 --port 8082
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import routes_admin, routes_agent, routes_public, routes_reservations
from app.core.config import parametres
from app.core.db import initialiser_schema
from app.core.errors import enregistrer_gestionnaires
from app.services import evenements, reservation_service, seed

DESCRIPTION = """
Services Web REST de la **station de louage de Sfax**.

Cette application est un fournisseur de services autonome : elle gère ses
chauffeurs, véhicules, destinations, files d'attente, places, réservations,
check-in, départs et son historique dans sa propre base `sfax.db`.

**Authentification**
* `X-API-Key` : clé de service, utilisée par la plateforme partenaire LouageConnect ;
* `Authorization: Bearer <JWT>` : agents de la station (`POST /auth/token`) ;
* `X-API-Key` (clé d'administration) : opérations d'administration et de simulation.

**Identifiants** — les louages sont identifiés globalement sous la forme
`sfax:<id local>` afin d'éviter toute collision avec les autres stations.
"""


@asynccontextmanager
async def cycle_de_vie(app: FastAPI):
    initialiser_schema()
    seed.initialiser()
    arret = asyncio.Event()
    taches = [
        asyncio.create_task(evenements.boucle_transmission(arret)),
        asyncio.create_task(_boucle_expirations(arret)),
    ]
    try:
        yield
    finally:
        arret.set()
        for tache in taches:
            tache.cancel()
        await asyncio.gather(*taches, return_exceptions=True)


async def _boucle_expirations(arret: asyncio.Event) -> None:
    """Libère périodiquement les places des réservations non honorées."""
    while not arret.is_set():
        try:
            await asyncio.to_thread(reservation_service.balayer_expirations)
        except Exception:  # noqa: BLE001 - ne doit jamais interrompre le service
            pass
        try:
            await asyncio.wait_for(
                arret.wait(), timeout=parametres.intervalle_expiration_secondes
            )
        except asyncio.TimeoutError:
            pass


app = FastAPI(
    title="Station de louage de Sfax — API REST",
    description=DESCRIPTION,
    version="1.0.0",
    lifespan=cycle_de_vie,
    contact={"name": "LouageConnect", "url": "http://127.0.0.1:8000"},
    openapi_tags=[
        {"name": "Consultation", "description": "Trajets, louages, disponibilités, tarifs."},
        {"name": "Réservations", "description": "Cycle de vie des réservations."},
        {"name": "Exploitation", "description": "Opérations de l'agent de station."},
        {"name": "Administration", "description": "Santé, horloge, données de simulation."},
    ],
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(parametres.cors_origines),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "PUT", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key", "Idempotency-Key"],
)

enregistrer_gestionnaires(app)

app.include_router(routes_public.routeur)
app.include_router(routes_reservations.routeur)
app.include_router(routes_agent.routeur)
app.include_router(routes_admin.routeur)


@app.get("/", include_in_schema=False)
def racine() -> dict:
    return {
        "service": parametres.station_nom,
        "protocole": "REST",
        "openapi": "/openapi.json",
        "documentation": "/docs",
        "sante": "/sante",
        "contrat": "/contrat",
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app", host=parametres.host, port=parametres.port, log_level="info"
    )
