# -*- coding: utf-8 -*-
"""Plateforme LouageConnect — application FastAPI.

LouageConnect est à la fois **consommateur** des services Web des stations
partenaires (SOAP pour Gafsa, REST pour Sfax) et **fournisseur** de son propre
service Web REST, décrit en OpenAPI, que consomment les interfaces React.

Elle n'accède jamais aux bases des stations : toute information vient d'un
appel de service Web, et toute écriture passe par une opération publiée par la
station concernée.

Par défaut le serveur n'écoute que sur l'interface de bouclage
(``127.0.0.1``) : rien n'est exposé au-delà du poste.
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.adaptateurs import fabrique
from app.api import routes_admin, routes_evenements, routes_supervision, routes_voyageur
from app.api.schemas import Sante
from app.core import clock, db, errors
from app.core.config import PARAMETRES
from app.repositories import workflows as depot_workflows
from app.services import diffusion, saga, voyages

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)-28s %(message)s")
LOGGER = logging.getLogger("louageconnect")

#: Périodicité des tâches de fond, en secondes de temps réel.
INTERVALLE_ECHEANCES_S = 10.0
INTERVALLE_PLACES_S = 20.0
INTERVALLE_COMPENSATIONS_S = 30.0


# --------------------------------------------------------------------------- #
# Tâches de fond
# --------------------------------------------------------------------------- #
async def _boucle(nom: str, intervalle: float, travail: Any) -> None:
    """Exécute périodiquement une tâche synchrone, sans bloquer la boucle.

    Les tâches ne doivent jamais faire tomber le serveur : une erreur est
    consignée et la boucle continue.
    """
    while True:
        try:
            await asyncio.sleep(intervalle)
            resultat = await asyncio.to_thread(travail)
            if resultat:
                LOGGER.debug("Tâche %s : %s", nom, resultat)
        except asyncio.CancelledError:
            LOGGER.info("Tâche de fond « %s » arrêtée", nom)
            raise
        except Exception as erreur:  # pragma: no cover - robustesse
            LOGGER.warning("Tâche de fond « %s » en échec : %s", nom, erreur)


def _echeances() -> Any:
    resultat = saga.balayer_echeances(limite=50)
    return resultat if resultat.get("workflows_expires") else None


def _places() -> Any:
    resultat = voyages.rafraichir_places(limite=100)
    return resultat if resultat.get("changements") else None


def _compensations() -> Any:
    resultat = saga.rejouer_compensations(limite=10)
    return resultat if resultat.get("workflows_traites") else None


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Démarrage et arrêt ordonnés de la plateforme."""
    PARAMETRES.repertoire_base().mkdir(parents=True, exist_ok=True)
    db.initialiser_schema()
    LOGGER.info("Base de la plateforme : %s", PARAMETRES.chemin_base)

    catalogue = fabrique.catalogue()
    LOGGER.info("Catalogue de stations « %s » : %s", catalogue.version,
                ", ".join(f"{s.id} ({s.protocole})"
                          for s in catalogue.toutes(actives_seulement=False)))

    diffusion.DIFFUSEUR.demarrer(asyncio.get_running_loop())

    # Reprise : la plateforme redémarre peut-être au milieu d'un workflow.
    # Elle demande l'état réel aux stations avant de décider quoi que ce soit.
    try:
        reprise = await asyncio.to_thread(saga.reprendre)
        if reprise.get("workflows_repris"):
            LOGGER.info("Reprise après démarrage : %s", reprise)
    except Exception as erreur:  # pragma: no cover - stations indisponibles
        LOGGER.warning("Reprise impossible pour le moment : %s", erreur)

    taches = [
        asyncio.create_task(_boucle("échéances", INTERVALLE_ECHEANCES_S,
                                    _echeances)),
        asyncio.create_task(_boucle("places", INTERVALLE_PLACES_S, _places)),
        asyncio.create_task(_boucle("compensations",
                                    INTERVALLE_COMPENSATIONS_S,
                                    _compensations)),
    ]
    LOGGER.info("LouageConnect écoute sur http://%s:%d (documentation : /docs)",
                PARAMETRES.hote, PARAMETRES.port)
    try:
        yield
    finally:
        for tache in taches:
            tache.cancel()
        await asyncio.gather(*taches, return_exceptions=True)
        fabrique.oublier()
        db.fermer()
        LOGGER.info("LouageConnect arrêté proprement")


# --------------------------------------------------------------------------- #
# Application
# --------------------------------------------------------------------------- #
DESCRIPTION = """
Plateforme d'intégration des stations de louage.

**Architecture orientée services.** LouageConnect ne détient ni les louages,
ni les places : chaque station reste autonome et propriétaire de ses données.
La plateforme consomme les contrats publiés par les stations —
`WSDL` pour Gafsa (SOAP 1.1), `OpenAPI` pour Sfax (REST) — et publie à son
tour le contrat REST décrit ici.

**Ce qu'elle apporte.** Une vue du réseau entier, la recherche d'itinéraires
avec correspondance, et la réservation de plusieurs places dans des stations
différentes par une orchestration *Saga* avec transactions compensatoires :
en l'absence de transaction distribuée entre services autonomes, un échec de
second segment libère les places déjà prises.

**Traçabilité.** Chaque opération porte un identifiant de corrélation,
présenté aux stations et consigné : `/supervision/correlations/{id}` rejoue la
suite exacte des appels SOAP et REST réellement émis.
"""

app = FastAPI(
    title=PARAMETRES.nom,
    version=PARAMETRES.version,
    description=DESCRIPTION,
    summary="Intégration des stations de louage par services Web",
    lifespan=lifespan,
    openapi_tags=[
        {"name": "Espace voyageur",
         "description": "Comptes, recherche d'itinéraires, réservation, suivi."},
        {"name": "Événements et temps réel",
         "description": "Webhooks des stations et canaux WebSocket."},
        {"name": "Supervision technique",
         "description": "Appels de services Web observés, contrats, workflows."},
        {"name": "Administration technique",
         "description": "Horloge simulée, tâches d'exploitation, remise à zéro."},
        {"name": "Plateforme", "description": "Santé et contrat de la plateforme."},
    ],
)

class ErreursInattenduesMiddleware(BaseHTTPMiddleware):
    """Transforme une exception non prévue en réponse JSON de la maison.

    Placée *à l'intérieur* du filtre CORS pour que la réponse d'erreur porte
    elle aussi les en-têtes d'origine : sans cela, le navigateur ne voit
    qu'un « Failed to fetch » et l'interface accuse à tort le service d'être
    arrêté. La trace complète reste dans le journal du serveur ; le client,
    lui, reçoit un message et l'identifiant de corrélation pour retrouver
    l'appel.
    """

    async def dispatch(self, request: Request, appel_suivant: Any) -> Response:
        try:
            return await appel_suivant(request)
        except Exception:
            correlation_id = getattr(request.state, "correlation_id", None)
            LOGGER.exception("Erreur inattendue sur %s %s (corrélation %s)",
                             request.method, request.url.path, correlation_id)
            return JSONResponse(status_code=500, content={"erreur": {
                "code": "ERREUR_INTERNE",
                "message": ("Erreur interne de la plateforme. "
                            "Le détail figure dans le journal du serveur."),
                "details": {"correlation_id": correlation_id,
                            "chemin": request.url.path},
            }})


app.add_middleware(ErreursInattenduesMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(PARAMETRES.cors_origines),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key",
                   "X-Correlation-Id", "Idempotency-Key", "X-Station-Id",
                   "X-Event-Id"],
    expose_headers=["X-Correlation-Id"],
)


class CorrelationMiddleware(BaseHTTPMiddleware):
    """Garantit un identifiant de corrélation à chaque requête entrante.

    Si le client en fournit un, il est conservé : la trace du navigateur, de
    la plateforme et des deux stations porte alors le même identifiant.
    """

    async def dispatch(self, request: Request, appel_suivant: Any) -> Response:
        correlation_id = (request.headers.get("x-correlation-id")
                          or saga.nouvelle_correlation())
        request.state.correlation_id = correlation_id
        reponse: Response = await appel_suivant(request)
        reponse.headers["X-Correlation-Id"] = correlation_id
        return reponse


app.add_middleware(CorrelationMiddleware)

errors.enregistrer_gestionnaires(app)

app.include_router(routes_voyageur.routeur)
app.include_router(routes_evenements.routeur)
app.include_router(routes_supervision.routeur)
app.include_router(routes_admin.routeur)


# --------------------------------------------------------------------------- #
# Santé et contrat de la plateforme
# --------------------------------------------------------------------------- #
@app.get("/sante", response_model=Sante, tags=["Plateforme"],
         summary="Santé de la plateforme")
def sante() -> dict[str, Any]:
    """Santé de la plateforme elle-même, sans appeler les stations.

    L'état des stations est délibérément séparé (``/supervision/stations``) :
    la plateforme reste debout quand une station tombe, et le dire franchement
    fait partie du contrat.
    """
    try:
        db.lire_un("SELECT 1 AS ok")
        base = "OK"
    except Exception as erreur:  # pragma: no cover
        base = f"INDISPONIBLE : {erreur}"
    catalogue = fabrique.catalogue()
    stats = depot_workflows.statistiques()
    return {
        "statut": "OK" if base == "OK" else "DEGRADE",
        "plateforme": PARAMETRES.nom,
        "version": PARAMETRES.version,
        "version_contrat": PARAMETRES.version_contrat,
        "role": "Intégrateur de services : consommateur SOAP et REST, "
                "fournisseur REST",
        "horloge": clock.etat(),
        "base_de_donnees": base,
        "catalogue": {
            "version": catalogue.version,
            "stations_declarees": len(catalogue.toutes(actives_seulement=False)),
            "stations_actives": len(catalogue.toutes()),
            "annuaire_dynamique": False,
        },
        "stations": {
            station.id: {"protocole": station.protocole,
                         "adresse_service": station.adresse_service,
                         "adresse_contrat": station.adresse_contrat,
                         "actif": station.actif}
            for station in catalogue.toutes(actives_seulement=False)
        },
        "workflows": stats,
    }


@app.get("/", tags=["Plateforme"], summary="Point d'entrée et contrat")
def racine() -> dict[str, Any]:
    return {
        "plateforme": PARAMETRES.nom,
        "version": PARAMETRES.version,
        "contrat_openapi": "/openapi.json",
        "documentation": "/docs",
        "sante": "/sante",
        "temps_reel": {"voyageur": "/ws/voyageur", "technique": "/ws/technique"},
        "webhooks_stations": "/webhooks/stations",
        "stations_partenaires": [
            {"id": station.id, "protocole": station.protocole,
             "contrat": station.adresse_contrat}
            for station in fabrique.catalogue().toutes(actives_seulement=False)
        ],
    }
