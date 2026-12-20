# -*- coding: utf-8 -*-
"""Santé du service, horloge de simulation et administration des données."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query

from app.api.deps import Appelant, admin_requis, agent_requis, appelant_lecture
from app.core import clock
from app.core.config import parametres
from app.core.db import initialiser_schema, reinitialiser_donnees
from app.core.errors import RequeteInvalide
from app.models import schemas
from app.repositories import station_repo as repo
from app.services import evenements, reservation_service, seed

routeur = APIRouter(tags=["Administration"])

VERSION_CONTRAT = "1.0.0"


@routeur.get("/sante", response_model=schemas.Sante, summary="Health check de la station")
def sante() -> dict:
    return {
        "statut": "OK",
        "station_id": parametres.station_id,
        "station_nom": parametres.station_nom,
        "ville": parametres.ville,
        "version_contrat": VERSION_CONTRAT,
        "protocole": "REST",
        "horloge": clock.etat(),
        "base_de_donnees": parametres.base_de_donnees.name,
        "louages_actifs": repo.compter(
            "SELECT COUNT(*) FROM louages WHERE etat NOT IN "
            "('EN_TRAJET','ARRIVE','INDISPONIBLE')"
        ),
        "evenements_en_attente": evenements.nb_en_attente(),
    }


@routeur.get("/horloge", summary="État de l'horloge (réelle ou simulée)")
def lire_horloge() -> dict:
    return clock.etat()


@routeur.put("/admin/horloge", summary="Régler l'horloge de simulation")
def regler_horloge(
    corps: schemas.ReglageHorloge, _: Appelant = Depends(admin_requis)
) -> dict:
    if corps.reference_simulee is None:
        clock.reinitialiser()
        return clock.etat()
    reference = clock.depuis_iso(corps.reference_simulee)
    if reference is None:
        raise RequeteInvalide("Date de référence invalide (format ISO-8601 attendu).")
    clock.configurer(reference, corps.vitesse)
    return clock.etat()


@routeur.post("/admin/initialiser", summary="Créer le schéma et les données initiales")
def initialiser(
    forcer: bool = Query(default=False), _: Appelant = Depends(admin_requis)
) -> dict:
    initialiser_schema()
    if forcer:
        reinitialiser_donnees()
    return seed.initialiser(forcer=forcer)


@routeur.post(
    "/admin/reinitialiser",
    summary="Réinitialiser les données de la station (opération protégée)",
)
def reinitialiser(
    confirmation: str = Query(
        ..., description="Doit valoir exactement « REINITIALISER-SFAX »."
    ),
    _: Appelant = Depends(admin_requis),
) -> dict:
    if confirmation != "REINITIALISER-SFAX":
        raise RequeteInvalide(
            "Confirmation incorrecte : la réinitialisation a été refusée.",
            {"attendu": "REINITIALISER-SFAX"},
        )
    reinitialiser_donnees()
    initialiser_schema()
    resultat = seed.initialiser(forcer=True)
    return {"reinitialise": True, **resultat}


@routeur.post("/admin/expirations", summary="Forcer le balayage des réservations expirées")
def balayer(_: Appelant = Depends(admin_requis)) -> dict:
    expirees = reservation_service.balayer_expirations()
    return {"expirees": expirees, "nombre": len(expirees)}


@routeur.get("/evenements", summary="Journal local des événements publiés")
def journal_evenements(
    limite: int = Query(default=50, ge=1, le=300),
    _: Appelant = Depends(appelant_lecture),
) -> dict:
    return {
        "station_id": parametres.station_id,
        "en_attente": evenements.nb_en_attente(),
        "derniers": evenements.journal_local(limite),
    }


@routeur.post("/admin/evenements/{event_id}/rejouer", summary="Rejouer un événement")
def rejouer_evenement(event_id: str, _: Appelant = Depends(admin_requis)) -> dict:
    rejoue = evenements.rejouer(event_id)
    return {"event_id": event_id, "replace_en_file": rejoue}


@routeur.post(
    "/admin/evenements/rejouer-epuises",
    summary="Remettre en file les événements dont les tentatives sont épuisées",
)
def rejouer_evenements_epuises(_: Appelant = Depends(agent_requis)) -> dict:
    remis = evenements.rejouer_epuises()
    return {"remis_en_file": remis, "en_attente": evenements.nb_en_attente()}


@routeur.get("/contrat", summary="Description du contrat de service")
def contrat() -> dict:
    return {
        "station_id": parametres.station_id,
        "station_nom": parametres.station_nom,
        "ville": parametres.ville,
        "protocole": "REST",
        "version_contrat": VERSION_CONTRAT,
        "description_openapi": "/openapi.json",
        "documentation": "/docs",
        "authentification": {
            "partenaire": "en-tête X-API-Key (clé de service)",
            "agent": "Authorization: Bearer <JWT> obtenu via POST /auth/token",
            "administration": "en-tête X-API-Key (clé d'administration)",
        },
        "operations": [
            "GET /trajets", "GET /louages", "GET /louages/{id}",
            "GET /louages/{id}/disponibilite", "GET /louages/{id}/estimation",
            "GET /tarifs", "GET /departs", "GET /historique", "GET /files-attente",
            "POST /reservations", "GET /reservations/{code}",
            "PATCH /reservations/{code}", "DELETE /reservations/{code}",
            "POST /reservations/{code}/check-in",
            "POST /louages/{id}/passagers", "POST /louages/{id}/depart",
            "POST /louages/{id}/arrivee",
        ],
    }
