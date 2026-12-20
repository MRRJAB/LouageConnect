# -*- coding: utf-8 -*-
"""Ressources de consultation de la station de Sfax (contrat REST)."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query

from app.api.deps import Appelant, appelant_lecture
from app.core.config import parametres
from app.core.errors import RessourceIntrouvable
from app.models import schemas
from app.repositories import station_repo as repo
from app.services import louage_service, stats_service

routeur = APIRouter(tags=["Consultation"], dependencies=[Depends(appelant_lecture)])


@routeur.get("/trajets", response_model=list[schemas.Trajet], summary="Trajets desservis")
def lister_trajets() -> list[dict]:
    """Liaisons desservies par la station, avec l'état agrégé de la file."""
    sortie = []
    for destination in repo.destinations():
        louages = repo.louages(destination=destination["ville"], actifs_seulement=True)
        libres = sum(
            louage_service.places_libres(l)
            for l in louages
            if l["etat"] in ("EN_REMPLISSAGE", "PRESQUE_COMPLET")
        )
        sortie.append(
            {
                "id": f"{parametres.station_id}:trajet:{destination['id']}",
                "station_id": parametres.station_id,
                "ville_depart": parametres.ville,
                "ville_arrivee": destination["ville"],
                "distance_km": float(destination["distance_km"]),
                "duree_minutes": int(destination["duree_minutes"]),
                "tarif_dt": float(destination["tarif_dt"]),
                "louages_en_file": len(louages),
                "places_disponibles_immediates": libres,
            }
        )
    return sortie


@routeur.get("/louages", response_model=list[schemas.Louage], summary="Louages de la station")
def lister_louages(
    destination: Optional[str] = Query(default=None, description="Filtre par ville d'arrivée."),
    etat: Optional[str] = Query(default=None, description="Filtre par état du louage."),
    actifs_seulement: bool = Query(default=False, description="Exclut partis/arrivés/indisponibles."),
) -> list[dict]:
    lignes = repo.louages(
        destination=destination,
        etats=[etat] if etat else None,
        actifs_seulement=actifs_seulement,
    )
    return [louage_service.louage_dict(l) for l in lignes]


@routeur.get("/louages/{louage_id}", response_model=schemas.Louage, summary="Détail d'un louage")
def obtenir_louage(louage_id: str) -> dict:
    return louage_service.louage_dict(louage_service.obtenir_louage(louage_id))


@routeur.get(
    "/louages/{louage_id}/disponibilite",
    response_model=schemas.Disponibilite,
    summary="Disponibilité détaillée des places",
)
def disponibilite(louage_id: str) -> dict:
    ligne = louage_service.obtenir_louage(louage_id)
    return louage_service.disponibilite_dict(ligne)


@routeur.get(
    "/louages/{louage_id}/estimation",
    response_model=schemas.EstimationAttente,
    summary="Estimation statistique du temps d'attente",
)
def estimation(louage_id: str) -> dict:
    return stats_service.estimer_attente(louage_id)


@routeur.get("/tarifs", response_model=list[schemas.Tarif], summary="Tarifs par destination")
def lister_tarifs(destination: Optional[str] = None) -> list[dict]:
    if destination:
        ligne = repo.destination_par_ville(destination)
        if ligne is None:
            raise RessourceIntrouvable(f"Destination « {destination} » non desservie.")
        lignes = [ligne]
    else:
        lignes = repo.destinations()
    return [
        {
            "station_id": parametres.station_id,
            "ville_depart": parametres.ville,
            "ville_arrivee": l["ville"],
            "tarif_dt": float(l["tarif_dt"]),
            "devise": "TND",
            "distance_km": float(l["distance_km"]),
            "duree_minutes": int(l["duree_minutes"]),
        }
        for l in lignes
    ]


@routeur.get("/departs", summary="Ordre de départ par destination")
def lister_departs(destination: Optional[str] = None) -> list[dict]:
    return stats_service.informations_departs(destination)


@routeur.get(
    "/historique",
    response_model=list[schemas.HistoriqueDepart],
    summary="Historique des départs",
)
def lister_historique(
    destination: Optional[str] = None,
    limite: int = Query(default=100, ge=1, le=1000),
) -> list[dict]:
    return [
        {
            "id": int(l["id"]),
            "destination": l["destination"],
            "immatriculation": l["immatriculation"],
            "depart_le": l["depart_le"],
            "arrivee_le": l["arrivee_le"],
            "duree_remplissage_minutes": (
                float(l["duree_remplissage_minutes"])
                if l["duree_remplissage_minutes"] is not None else None
            ),
            "nb_passagers": int(l["nb_passagers"]),
            "capacite": int(l["capacite"]),
            "taux_occupation": round(int(l["nb_passagers"]) / int(l["capacite"]), 3),
            "jour_semaine": int(l["jour_semaine"]),
            "creneau_heure": int(l["creneau_heure"]),
            "origine": l["origine"],
        }
        for l in repo.historique_departs(destination=destination, limite=limite)
    ]


@routeur.get(
    "/files-attente", response_model=list[schemas.FileAttente], summary="Files d'attente"
)
def lister_files(destination: Optional[str] = None) -> list[dict]:
    destinations = (
        [repo.destination_par_ville(destination)] if destination else repo.destinations()
    )
    sortie = []
    for dest in destinations:
        if dest is None:
            raise RessourceIntrouvable(f"Destination « {destination} » non desservie.")
        lignes = repo.louages(destination=dest["ville"], actifs_seulement=True)
        sortie.append(
            {
                "destination": dest["ville"],
                "louages": [louage_service.louage_dict(l) for l in lignes],
            }
        )
    return sortie


@routeur.get("/destinations", response_model=list[schemas.Destination], summary="Destinations")
def lister_destinations(_: Appelant = Depends(appelant_lecture)) -> list[dict]:
    return [
        {
            "id": int(l["id"]),
            "ville": l["ville"],
            "distance_km": float(l["distance_km"]),
            "duree_minutes": int(l["duree_minutes"]),
            "tarif_dt": float(l["tarif_dt"]),
            "actif": bool(l["actif"]),
        }
        for l in repo.destinations(actives_seulement=False)
    ]
