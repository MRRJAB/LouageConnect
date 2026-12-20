# -*- coding: utf-8 -*-
"""Ressource « réservations » de la station de Sfax.

L'en-tête `Idempotency-Key` rend la création rejouable sans effet de bord :
deux requêtes identiques renvoient la même réservation (200 au lieu de 201).
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Body, Depends, Header, Query, Response, status

from app.api.deps import Appelant, appelant_lecture, appelant_reservation
from app.core.errors import RequeteInvalide
from app.models import schemas
from app.repositories import station_repo as repo
from app.services import reservation_service

routeur = APIRouter(tags=["Réservations"])


@routeur.post(
    "/reservations",
    response_model=schemas.Reservation,
    status_code=status.HTTP_201_CREATED,
    summary="Bloquer temporairement une ou plusieurs places",
    responses={
        200: {"description": "Réservation déjà créée (clé d'idempotence rejouée)."},
        409: {"description": "Capacité, quota en ligne ou état du louage incompatible."},
    },
)
def creer_reservation(
    reponse: Response,
    corps: schemas.ReservationCreation,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    appelant: Appelant = Depends(appelant_reservation),
) -> dict:
    reservation, deja = reservation_service.creer(
        louage_identifiant=corps.louage_id,
        nom_passager=corps.nom_passager,
        nb_places=corps.nb_places,
        telephone=corps.telephone,
        source=corps.source.value,
        correlation_id=corps.correlation_id,
        cle_idempotence=idempotency_key,
    )
    if deja:
        reponse.status_code = status.HTTP_200_OK
    else:
        reponse.headers["Location"] = f"/reservations/{reservation['code']}"
    return reservation


@routeur.get(
    "/reservations",
    response_model=list[schemas.Reservation],
    summary="Lister les réservations de la station",
)
def lister_reservations(
    etat: Optional[str] = Query(default=None),
    limite: int = Query(default=100, ge=1, le=500),
    _: Appelant = Depends(appelant_lecture),
) -> list[dict]:
    lignes = repo.reservations(etats=[etat] if etat else None, limite=limite)
    return [reservation_service.reservation_dict(l) for l in lignes]


@routeur.get(
    "/reservations/{code}",
    response_model=schemas.Reservation,
    summary="État d'une réservation",
)
def obtenir_reservation(
    code: str, _: Appelant = Depends(appelant_lecture)
) -> dict:
    return reservation_service.obtenir(code)


@routeur.patch(
    "/reservations/{code}",
    response_model=schemas.Reservation,
    summary="Confirmer une réservation ou enregistrer le check-in",
)
def modifier_reservation(
    code: str,
    corps: schemas.ReservationModification = Body(...),
    _: Appelant = Depends(appelant_reservation),
) -> dict:
    action = corps.action.strip().lower().replace("_", "-")
    if action == "confirmer":
        return reservation_service.confirmer(code)
    if action in ("check-in", "checkin"):
        return reservation_service.check_in(code)
    raise RequeteInvalide(
        f"Action « {corps.action} » inconnue : utilisez « confirmer » ou « check-in ».",
        {"actions_valides": ["confirmer", "check-in"]},
    )


@routeur.post(
    "/reservations/{code}/check-in",
    response_model=schemas.Reservation,
    summary="Check-in du voyageur présent à la station",
)
def check_in(code: str, _: Appelant = Depends(appelant_reservation)) -> dict:
    return reservation_service.check_in(code)


@routeur.delete(
    "/reservations/{code}",
    response_model=schemas.Reservation,
    summary="Annuler une réservation (transaction compensatoire)",
)
def annuler_reservation(
    code: str,
    motif: Optional[str] = Query(default=None, max_length=200),
    _: Appelant = Depends(appelant_reservation),
) -> dict:
    return reservation_service.annuler(code, motif)
