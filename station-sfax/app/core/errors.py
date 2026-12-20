# -*- coding: utf-8 -*-
"""Erreurs métier et format d'erreur homogène de l'API REST."""
from __future__ import annotations

from typing import Any, Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class ErreurMetier(Exception):
    """Erreur fonctionnelle : code stable, message en français, statut HTTP."""

    def __init__(
        self,
        code: str,
        message: str,
        statut: int = 409,
        details: Optional[dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.statut = statut
        self.details = details or {}

    def payload(self) -> dict[str, Any]:
        return {"erreur": {"code": self.code, "message": self.message, "details": self.details}}


class RessourceIntrouvable(ErreurMetier):
    def __init__(self, message: str, details: Optional[dict] = None) -> None:
        super().__init__("RESSOURCE_INTROUVABLE", message, 404, details)


class RequeteInvalide(ErreurMetier):
    def __init__(self, message: str, details: Optional[dict] = None) -> None:
        super().__init__("REQUETE_INVALIDE", message, 400, details)


class ConflitEtat(ErreurMetier):
    def __init__(self, code: str, message: str, details: Optional[dict] = None) -> None:
        super().__init__(code, message, 409, details)


class NonAutorise(ErreurMetier):
    def __init__(self, message: str = "Authentification requise.") -> None:
        super().__init__("NON_AUTHENTIFIE", message, 401)


class AccesRefuse(ErreurMetier):
    def __init__(self, message: str = "Accès refusé pour ce rôle.") -> None:
        super().__init__("ACCES_REFUSE", message, 403)


CODES = {
    "CAPACITE_DEPASSEE": "Le nombre de places demandé dépasse les places disponibles.",
    "QUOTA_EN_LIGNE_ATTEINT": "Le quota de places réservables en ligne est atteint.",
    "LOUAGE_NON_RESERVABLE": "Ce louage n'accepte plus de réservation.",
    "LOUAGE_DEJA_PARTI": "Ce louage est déjà parti.",
    "RESERVATION_EXPIREE": "La réservation a expiré.",
    "RESERVATION_ANNULEE": "La réservation est déjà annulée.",
    "TRANSITION_INTERDITE": "La transition d'état demandée n'est pas autorisée.",
    "DEPART_IMPOSSIBLE": "Les conditions de départ ne sont pas réunies.",
}


def enregistrer_gestionnaires(app: FastAPI) -> None:
    @app.exception_handler(ErreurMetier)
    async def _metier(_: Request, exc: ErreurMetier) -> JSONResponse:
        return JSONResponse(status_code=exc.statut, content=exc.payload())

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "erreur": {
                    "code": "VALIDATION_ECHOUEE",
                    "message": "Les données transmises sont invalides.",
                    "details": {"champs": exc.errors()},
                }
            },
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "erreur": {
                    "code": f"HTTP_{exc.status_code}",
                    "message": str(exc.detail),
                    "details": {},
                }
            },
        )
