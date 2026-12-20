# -*- coding: utf-8 -*-
"""Opérations d'exploitation de la station de Sfax (espace agent).

Ces ressources alimentent l'interface agent de Sfax, qui fonctionne
indépendamment de la plateforme LouageConnect.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Body, Depends, Query, status

from app.api.deps import Appelant, agent_requis, appelant_lecture
from app.core import clock
from app.core.config import parametres
from app.core.db import transaction
from app.core.errors import ConflitEtat, NonAutorise, RessourceIntrouvable
from app.core.security import creer_jeton, verifier_mot_de_passe
from app.models import schemas
from app.repositories import station_repo as repo
from app.services import louage_service, stats_service

routeur = APIRouter(tags=["Exploitation"])


# --------------------------------------------------------------------------- #
# Authentification des agents
# --------------------------------------------------------------------------- #
@routeur.post("/auth/token", response_model=schemas.Jeton, summary="Jeton d'agent (JWT)")
def obtenir_jeton(corps: schemas.DemandeJeton) -> dict:
    ligne = repo.utilisateur(corps.identifiant)
    if ligne is None or not verifier_mot_de_passe(
        corps.mot_de_passe, ligne["mot_de_passe_hash"]
    ):
        raise NonAutorise("Identifiant ou mot de passe incorrect.")
    jeton, duree = creer_jeton(
        ligne["identifiant"], ligne["role"], ligne["nom_complet"]
    )
    return {
        "access_token": jeton,
        "token_type": "bearer",
        "expire_dans": duree,
        "role": ligne["role"],
        "nom_complet": ligne["nom_complet"],
        "station_id": parametres.station_id,
    }


@routeur.get("/auth/moi", summary="Identité de l'appelant")
def identite(appelant: Appelant = Depends(appelant_lecture)) -> dict:
    return {
        "identite": appelant.identite,
        "role": appelant.role,
        "via": appelant.via,
        "station_id": parametres.station_id,
    }


# --------------------------------------------------------------------------- #
# Référentiel : chauffeurs, véhicules, destinations
# --------------------------------------------------------------------------- #
@routeur.get("/chauffeurs", response_model=list[schemas.Chauffeur], summary="Chauffeurs")
def lister_chauffeurs(_: Appelant = Depends(appelant_lecture)) -> list[dict]:
    return [
        {
            "id": int(l["id"]), "nom": l["nom"], "telephone": l["telephone"],
            "numero_permis": l["numero_permis"], "actif": bool(l["actif"]),
        }
        for l in repo.chauffeurs()
    ]


@routeur.post(
    "/chauffeurs",
    response_model=schemas.Chauffeur,
    status_code=status.HTTP_201_CREATED,
    summary="Ajouter un chauffeur",
)
def creer_chauffeur(
    corps: schemas.ChauffeurCreation, _: Appelant = Depends(agent_requis)
) -> dict:
    with transaction() as conn:
        existe = conn.execute(
            "SELECT id FROM chauffeurs WHERE numero_permis = ?", (corps.numero_permis,)
        ).fetchone()
        if existe is not None:
            raise ConflitEtat(
                "PERMIS_DEJA_ENREGISTRE",
                f"Le permis {corps.numero_permis} est déjà enregistré.",
            )
        curseur = conn.execute(
            "INSERT INTO chauffeurs (nom, telephone, numero_permis) VALUES (?,?,?)",
            (corps.nom.strip(), corps.telephone.strip(), corps.numero_permis.strip()),
        )
        nouveau = int(curseur.lastrowid)
    ligne = repo.chauffeur_par_id(nouveau)
    return {
        "id": nouveau, "nom": ligne["nom"], "telephone": ligne["telephone"],
        "numero_permis": ligne["numero_permis"], "actif": bool(ligne["actif"]),
    }


@routeur.patch("/chauffeurs/{chauffeur_id}", summary="Activer/désactiver un chauffeur")
def basculer_chauffeur(
    chauffeur_id: int, actif: bool = Query(...), _: Appelant = Depends(agent_requis)
) -> dict:
    if repo.chauffeur_par_id(chauffeur_id) is None:
        raise RessourceIntrouvable(f"Chauffeur {chauffeur_id} introuvable.")
    with transaction() as conn:
        conn.execute(
            "UPDATE chauffeurs SET actif = ? WHERE id = ?", (1 if actif else 0, chauffeur_id)
        )
    return {"id": chauffeur_id, "actif": actif}


@routeur.get("/vehicules", response_model=list[schemas.Vehicule], summary="Véhicules")
def lister_vehicules(_: Appelant = Depends(appelant_lecture)) -> list[dict]:
    return [
        {
            "id": int(l["id"]), "immatriculation": l["immatriculation"],
            "modele": l["modele"], "capacite": int(l["capacite"]),
            "chauffeur_id": l["chauffeur_id"], "chauffeur_nom": l["chauffeur_nom"],
            "actif": bool(l["actif"]),
        }
        for l in repo.vehicules()
    ]


@routeur.post(
    "/vehicules",
    response_model=schemas.Vehicule,
    status_code=status.HTTP_201_CREATED,
    summary="Ajouter un véhicule",
)
def creer_vehicule(
    corps: schemas.VehiculeCreation, _: Appelant = Depends(agent_requis)
) -> dict:
    if corps.chauffeur_id and repo.chauffeur_par_id(corps.chauffeur_id) is None:
        raise RessourceIntrouvable(f"Chauffeur {corps.chauffeur_id} introuvable.")
    with transaction() as conn:
        existe = conn.execute(
            "SELECT id FROM vehicules WHERE immatriculation = ?",
            (corps.immatriculation,),
        ).fetchone()
        if existe is not None:
            raise ConflitEtat(
                "IMMATRICULATION_EXISTANTE",
                f"Le véhicule {corps.immatriculation} existe déjà.",
            )
        curseur = conn.execute(
            "INSERT INTO vehicules (immatriculation, modele, capacite, chauffeur_id) "
            "VALUES (?,?,?,?)",
            (corps.immatriculation.strip().upper(), corps.modele.strip(),
             corps.capacite, corps.chauffeur_id),
        )
        nouveau = int(curseur.lastrowid)
    ligne = repo.vehicule_par_id(nouveau)
    return {
        "id": nouveau, "immatriculation": ligne["immatriculation"],
        "modele": ligne["modele"], "capacite": int(ligne["capacite"]),
        "chauffeur_id": ligne["chauffeur_id"], "chauffeur_nom": ligne["chauffeur_nom"],
        "actif": bool(ligne["actif"]),
    }


@routeur.patch("/vehicules/{vehicule_id}", summary="Activer/désactiver un véhicule")
def basculer_vehicule(
    vehicule_id: int, actif: bool = Query(...), _: Appelant = Depends(agent_requis)
) -> dict:
    if repo.vehicule_par_id(vehicule_id) is None:
        raise RessourceIntrouvable(f"Véhicule {vehicule_id} introuvable.")
    with transaction() as conn:
        conn.execute(
            "UPDATE vehicules SET actif = ? WHERE id = ?", (1 if actif else 0, vehicule_id)
        )
    return {"id": vehicule_id, "actif": actif}


@routeur.post(
    "/destinations",
    response_model=schemas.Destination,
    status_code=status.HTTP_201_CREATED,
    summary="Ajouter une destination desservie",
)
def creer_destination(
    corps: schemas.DestinationCreation, _: Appelant = Depends(agent_requis)
) -> dict:
    with transaction() as conn:
        existe = conn.execute(
            "SELECT id FROM destinations WHERE lower(ville) = lower(?)", (corps.ville,)
        ).fetchone()
        if existe is not None:
            raise ConflitEtat(
                "DESTINATION_EXISTANTE", f"La destination {corps.ville} existe déjà."
            )
        curseur = conn.execute(
            "INSERT INTO destinations (ville, distance_km, duree_minutes, tarif_dt) "
            "VALUES (?,?,?,?)",
            (corps.ville.strip(), corps.distance_km, corps.duree_minutes, corps.tarif_dt),
        )
        nouveau = int(curseur.lastrowid)
    ligne = repo.destination_par_id(nouveau)
    return {
        "id": nouveau, "ville": ligne["ville"],
        "distance_km": float(ligne["distance_km"]),
        "duree_minutes": int(ligne["duree_minutes"]),
        "tarif_dt": float(ligne["tarif_dt"]), "actif": bool(ligne["actif"]),
    }


@routeur.patch("/destinations/{destination_id}", summary="Modifier le tarif / l'activité")
def modifier_destination(
    destination_id: int,
    tarif_dt: Optional[float] = Query(default=None, gt=0),
    actif: Optional[bool] = Query(default=None),
    _: Appelant = Depends(agent_requis),
) -> dict:
    if repo.destination_par_id(destination_id) is None:
        raise RessourceIntrouvable(f"Destination {destination_id} introuvable.")
    with transaction() as conn:
        if tarif_dt is not None:
            conn.execute(
                "UPDATE destinations SET tarif_dt = ? WHERE id = ?",
                (tarif_dt, destination_id),
            )
        if actif is not None:
            conn.execute(
                "UPDATE destinations SET actif = ? WHERE id = ?",
                (1 if actif else 0, destination_id),
            )
    ligne = repo.destination_par_id(destination_id)
    return {
        "id": destination_id, "ville": ligne["ville"],
        "tarif_dt": float(ligne["tarif_dt"]), "actif": bool(ligne["actif"]),
    }


# --------------------------------------------------------------------------- #
# File d'attente et exploitation des louages
# --------------------------------------------------------------------------- #
@routeur.post(
    "/louages",
    response_model=schemas.Louage,
    status_code=status.HTTP_201_CREATED,
    summary="Placer un véhicule dans la file d'attente d'une destination",
)
def creer_louage(
    vehicule_id: int = Query(...),
    destination_id: int = Query(...),
    _: Appelant = Depends(agent_requis),
) -> dict:
    return louage_service.creer_louage(vehicule_id, destination_id)


@routeur.post(
    "/louages/{louage_id}/passagers",
    response_model=schemas.Passager,
    status_code=status.HTTP_201_CREATED,
    summary="Enregistrer un voyageur présent physiquement",
)
def enregistrer_passager(
    louage_id: str,
    corps: schemas.PassagerEnregistrement,
    _: Appelant = Depends(agent_requis),
) -> dict:
    return louage_service.enregistrer_passager_physique(
        louage_id, corps.nom, corps.nb_places
    )


@routeur.get("/louages/{louage_id}/passagers", summary="Passagers d'un louage")
def lister_passagers(louage_id: str, _: Appelant = Depends(appelant_lecture)) -> list[dict]:
    identifiant = louage_service.id_local(louage_id)
    return [
        {
            "id": int(l["id"]), "nom": l["nom"], "nb_places": int(l["nb_places"]),
            "origine": l["origine"], "reservation_id": l["reservation_id"],
            "enregistre_le": l["enregistre_le"],
        }
        for l in repo.passagers_du_louage(identifiant)
    ]


@routeur.get("/louages/{louage_id}/reservations", summary="Réservations d'un louage")
def lister_reservations_louage(
    louage_id: str, _: Appelant = Depends(appelant_lecture)
) -> list[dict]:
    from app.services import reservation_service

    identifiant = louage_service.id_local(louage_id)
    return [
        reservation_service.reservation_dict(l)
        for l in repo.reservations_du_louage(identifiant)
    ]


@routeur.post(
    "/louages/{louage_id}/depart",
    response_model=dict,
    summary="Confirmer le départ d'un louage",
)
def confirmer_depart(
    louage_id: str,
    corps: schemas.DemandeDepart = Body(default=schemas.DemandeDepart()),
    _: Appelant = Depends(agent_requis),
) -> dict:
    return louage_service.confirmer_depart(louage_id, corps.force, corps.motif)


@routeur.post(
    "/louages/{louage_id}/arrivee",
    response_model=schemas.Louage,
    summary="Confirmer l'arrivée d'un louage",
)
def confirmer_arrivee(
    louage_id: str,
    corps: schemas.DemandeArrivee = Body(default=schemas.DemandeArrivee()),
    _: Appelant = Depends(agent_requis),
) -> dict:
    return louage_service.confirmer_arrivee(louage_id, corps.motif)


@routeur.post(
    "/louages/{louage_id}/indisponible",
    response_model=schemas.Louage,
    summary="Déclarer un véhicule indisponible",
)
def declarer_indisponible(
    louage_id: str,
    motif: str = Query(..., min_length=3, max_length=200),
    _: Appelant = Depends(agent_requis),
) -> dict:
    return louage_service.declarer_indisponible(louage_id, motif)


# --------------------------------------------------------------------------- #
# Statistiques
# --------------------------------------------------------------------------- #
@routeur.get("/statistiques/frequentation", summary="Statistiques de fréquentation")
def statistiques(_: Appelant = Depends(appelant_lecture)) -> dict:
    return stats_service.statistiques_frequentation()


@routeur.get("/statistiques/taux-arrivee", summary="Taux d'arrivée mesurés")
def taux_arrivee(_: Appelant = Depends(appelant_lecture)) -> list[dict]:
    return stats_service.taux_arrivee_par_destination()


@routeur.get("/statistiques/tableau-bord", summary="Synthèse pour le tableau de bord agent")
def tableau_bord(_: Appelant = Depends(appelant_lecture)) -> dict:
    louages = repo.louages(actifs_seulement=True)
    par_etat: dict[str, int] = {}
    for ligne in louages:
        par_etat[ligne["etat"]] = par_etat.get(ligne["etat"], 0) + 1
    return {
        "station_id": parametres.station_id,
        "station_nom": parametres.station_nom,
        "ville": parametres.ville,
        "genere_le": clock.iso(),
        "louages_actifs": len(louages),
        "louages_par_etat": par_etat,
        "places_libres_total": sum(
            louage_service.places_libres(l)
            for l in louages
            if l["etat"] in ("EN_REMPLISSAGE", "PRESQUE_COMPLET")
        ),
        "passagers_presents_total": sum(int(l["places_occupees"]) for l in louages),
        "reservations_en_cours": repo.compter(
            "SELECT COUNT(*) FROM reservations WHERE etat IN "
            "('TEMPORAIRE','CONFIRMEE','CHECK_IN_EFFECTUE')"
        ),
        "departs_du_jour": repo.compter(
            "SELECT COUNT(*) FROM historique_departs WHERE substr(depart_le,1,10) = ?",
            (clock.iso()[:10],),
        ),
        "regles_metier": {
            "seuil_presque_complet": parametres.regles.seuil_presque_complet,
            "duree_blocage_secondes": parametres.regles.duree_blocage_secondes,
            "delai_presentation_secondes": parametres.regles.delai_presentation_secondes,
            "quota_reservation_en_ligne": parametres.regles.quota_reservation_en_ligne,
            "occupation_min_depart_force": parametres.regles.occupation_min_depart_force,
        },
    }
