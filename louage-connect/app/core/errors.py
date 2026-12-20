# -*- coding: utf-8 -*-
"""Erreurs de la plateforme.

Deux familles bien distinctes :

* :class:`ErreurPlateforme` — l'orchestrateur a pris une décision métier
  (itinéraire introuvable, correspondance infaisable, réservation inconnue) ;
* :class:`ErreurStation` — un service Web partenaire a échoué. La cause est
  qualifiée pour que la Saga sache s'il faut réessayer, compenser ou renoncer.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class ErreurPlateforme(Exception):
    """Erreur fonctionnelle de LouageConnect."""

    statut = 409
    code = "CONFLIT"

    def __init__(self, message: str, details: Optional[dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def payload(self) -> dict[str, Any]:
        return {"erreur": {"code": self.code, "message": self.message,
                           "details": self.details}}


class RequeteInvalide(ErreurPlateforme):
    statut = 400
    code = "REQUETE_INVALIDE"


class RessourceIntrouvable(ErreurPlateforme):
    statut = 404
    code = "RESSOURCE_INTROUVABLE"


class NonAutorise(ErreurPlateforme):
    statut = 401
    code = "NON_AUTHENTIFIE"


class AccesRefuse(ErreurPlateforme):
    statut = 403
    code = "ACCES_REFUSE"


class ConflitVoyageur(ErreurPlateforme):
    statut = 409
    code = "IDENTIFIANT_DEJA_UTILISE"


class ItineraireIntrouvable(ErreurPlateforme):
    statut = 404
    code = "ITINERAIRE_INTROUVABLE"


class OrchestrationEchouee(ErreurPlateforme):
    statut = 409
    code = "ORCHESTRATION_ECHOUEE"


# --------------------------------------------------------------------------- #
# Erreurs venues des stations partenaires
# --------------------------------------------------------------------------- #
#: Causes d'échec d'un appel de service Web.
#:
#: ``INJOIGNABLE``   : connexion impossible (station arrêtée).
#: ``DELAI_DEPASSE`` : la station n'a pas répondu dans le délai du catalogue.
#: ``REPONSE_INVALIDE`` : réponse non conforme au contrat (XML/JSON illisible).
#: ``FAUTE_METIER``  : la station a répondu correctement, par un refus motivé
#:                     (SOAP Fault ou erreur HTTP 4xx) — ne pas réessayer.
#: ``ERREUR_SERVEUR``: la station a échoué techniquement (HTTP 5xx, faute
#:                     SOAP « Server ») — reprise possible.
#: ``CIRCUIT_OUVERT``: le disjoncteur local refuse l'appel sans le tenter.
CAUSES = (
    "INJOIGNABLE",
    "DELAI_DEPASSE",
    "REPONSE_INVALIDE",
    "FAUTE_METIER",
    "ERREUR_SERVEUR",
    "CIRCUIT_OUVERT",
)

#: Causes pour lesquelles une nouvelle tentative a un sens.
CAUSES_REPRISABLES = ("INJOIGNABLE", "DELAI_DEPASSE", "ERREUR_SERVEUR")


class ErreurStation(Exception):
    """Échec d'un appel vers le service Web d'une station partenaire."""

    def __init__(self, station_id: str, operation: str, cause: str, message: str,
                 code_station: Optional[str] = None,
                 details: Optional[dict[str, Any]] = None,
                 statut_http: Optional[int] = None,
                 correlation_id: Optional[str] = None) -> None:
        super().__init__(f"[{station_id}:{operation}] {message}")
        self.station_id = station_id
        self.operation = operation
        self.cause = cause if cause in CAUSES else "ERREUR_SERVEUR"
        self.message = message
        self.code_station = code_station
        self.details = details or {}
        self.statut_http = statut_http
        self.correlation_id = correlation_id

    @property
    def reprisable(self) -> bool:
        """Vrai si une nouvelle tentative du même appel peut aboutir."""
        return self.cause in CAUSES_REPRISABLES

    @property
    def indeterminee(self) -> bool:
        """Vrai si l'on ignore si la station a traité la demande.

        Un délai dépassé ou une réponse perdue laissent l'état du partenaire
        incertain : la Saga doit alors vérifier avant de compenser.
        """
        return self.cause in ("DELAI_DEPASSE", "REPONSE_INVALIDE")

    def payload(self) -> dict[str, Any]:
        return {
            "erreur": {
                "code": "STATION_" + self.cause,
                "message": self.message,
                "details": {
                    "station": self.station_id,
                    "operation": self.operation,
                    "code_station": self.code_station,
                    "statut_http": self.statut_http,
                    "correlation_id": self.correlation_id,
                    **self.details,
                },
            }
        }


def statut_http_pour(erreur: ErreurStation) -> int:
    """Statut HTTP exposé par la plateforme pour un échec de station."""
    if erreur.cause == "FAUTE_METIER":
        return 409
    if erreur.cause == "DELAI_DEPASSE":
        return 504
    return 502


def enregistrer_gestionnaires(app: FastAPI) -> None:
    """Branche les gestionnaires d'erreurs sur l'application FastAPI."""

    @app.exception_handler(ErreurPlateforme)
    async def _plateforme(_: Request, erreur: ErreurPlateforme) -> JSONResponse:
        return JSONResponse(status_code=erreur.statut, content=erreur.payload())

    @app.exception_handler(ErreurStation)
    async def _station(_: Request, erreur: ErreurStation) -> JSONResponse:
        return JSONResponse(status_code=statut_http_pour(erreur),
                            content=erreur.payload())
