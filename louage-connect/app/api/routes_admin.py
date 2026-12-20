# -*- coding: utf-8 -*-
"""Administration technique de la plateforme.

Ces opérations ne relèvent pas du métier du voyageur : elles servent à
exploiter la plateforme et à conduire les expériences (temps simulé, balayages,
reprise des compensations, remise à zéro). Elles exigent la clé
d'administration et ne sont donc pas accessibles à un voyageur connecté.

L'horloge simulée mérite une note : la plateforme et les stations sont des
services autonomes, chacun avec son horloge. Pour qu'une expérience soit
cohérente, le réglage est **propagé** aux stations par leurs propres
opérations d'administration — jamais en écrivant dans leurs bases.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Body, Depends, Query

from app.adaptateurs import fabrique
from app.api import schemas
from app.api.deps import Appelant, admin_requis
from app.core import clock, db, journal
from app.core.errors import ErreurStation, RequeteInvalide
from app.services import graphe, notifications, saga, voyages

routeur = APIRouter(prefix="/admin", tags=["Administration technique"],
                    dependencies=[Depends(admin_requis)])


# --------------------------------------------------------------------------- #
# Horloge commune
# --------------------------------------------------------------------------- #
@routeur.get("/horloge", summary="État de l'horloge de la plateforme")
def etat_horloge() -> dict[str, Any]:
    return clock.etat()


@routeur.post("/horloge",
              summary="Régler l'horloge simulée, et celle des stations")
def regler_horloge(corps: schemas.ReglageHorloge) -> dict[str, Any]:
    """Cale le temps simulé de la plateforme puis, au besoin, des stations."""
    if corps.reference_simulee:
        reference = clock.depuis_iso(corps.reference_simulee)
        if reference is None:
            raise RequeteInvalide(
                "Référence de temps illisible : attendue au format ISO-8601, "
                f"reçue « {corps.reference_simulee} ».")
        clock.configurer(reference, corps.vitesse)
    else:
        clock.reinitialiser()

    stations: dict[str, Any] = {}
    if corps.propager:
        for station in fabrique.catalogue().toutes():
            adaptateur = fabrique.pour_administration(station)
            try:
                stations[station.id] = adaptateur.regler_horloge(
                    corps.reference_simulee, corps.vitesse)
            except ErreurStation as erreur:
                stations[station.id] = {"erreur": f"{erreur.cause} : "
                                                  f"{erreur.message}"}
    return {
        "plateforme": clock.etat(),
        "propagee": corps.propager,
        "stations": stations,
        "note": ("Les stations sont réglées par leurs propres opérations "
                 "d'administration ; la plateforme n'écrit jamais dans leurs "
                 "bases."),
    }


# --------------------------------------------------------------------------- #
# Tâches d'exploitation, déclenchées à la demande
# --------------------------------------------------------------------------- #
@routeur.post("/balayer-echeances",
              summary="Traiter les workflows dont le délai est dépassé")
def balayer_echeances(limite: int = Query(default=50, ge=1, le=500)
                      ) -> dict[str, Any]:
    return saga.balayer_echeances(limite=limite)


@routeur.post("/rejouer-compensations",
              summary="Reprendre les compensations restées incomplètes")
def rejouer_compensations(limite: int = Query(default=20, ge=1, le=200)
                          ) -> dict[str, Any]:
    return saga.rejouer_compensations(limite=limite)


@routeur.post("/rafraichir-places",
              summary="Réinterroger les stations sur les places actives")
def rafraichir_places(limite: int = Query(default=100, ge=1, le=500)
                      ) -> dict[str, Any]:
    return voyages.rafraichir_places(limite=limite)


@routeur.post("/stations/balayer-expirations",
              summary="Demander aux stations de balayer leurs expirations")
def balayer_expirations_stations(station_id: Optional[str] = Query(default=None)
                                 ) -> dict[str, Any]:
    """Relaie l'opération d'administration de chaque station.

    Utile pour les expériences : les places temporaires non confirmées
    doivent expirer côté station, car c'est elle qui détient les places.
    """
    stations = ([fabrique.catalogue().station(station_id)] if station_id
                else fabrique.catalogue().toutes())
    resultats: dict[str, Any] = {}
    for station in stations:
        adaptateur = fabrique.pour_administration(station)
        try:
            codes = adaptateur.balayer_expirations()
            resultats[station.id] = {"reservations_expirees": codes,
                                     "nb": len(codes)}
        except ErreurStation as erreur:
            resultats[station.id] = {"erreur": f"{erreur.cause} : "
                                               f"{erreur.message}"}
    return {"horodatage": clock.iso(), "stations": resultats}


@routeur.post("/reprendre",
              summary="Relancer la reprise des workflows en suspens")
def reprendre() -> dict[str, Any]:
    return saga.reprendre()


# --------------------------------------------------------------------------- #
# Catalogue, graphe, journal
# --------------------------------------------------------------------------- #
@routeur.post("/catalogue/recharger",
              summary="Recharger le fichier de stations partenaires")
def recharger_catalogue() -> dict[str, Any]:
    catalogue = fabrique.recharger_catalogue()
    graphe.invalider()
    return {"recharge": True, **catalogue.resume()}


@routeur.post("/graphe/invalider",
              summary="Forcer la reconstruction du graphe des liaisons")
def invalider_graphe() -> dict[str, Any]:
    graphe.invalider()
    return {"invalide": True,
            "note": "Le prochain appel reconstruira le graphe en interrogeant "
                    "les services « trajets » des stations."}


@routeur.post("/journal/vider",
              summary="Vider le journal des appels de services Web")
def vider_journal() -> dict[str, Any]:
    journal.vider()
    return {"vide": True}


# --------------------------------------------------------------------------- #
# Remise à zéro
# --------------------------------------------------------------------------- #
@routeur.post("/reinitialiser",
              summary="Vider les données de la plateforme")
def reinitialiser(conserver_voyageurs: bool = Query(default=True),
                  appelant: Appelant = Depends(admin_requis)) -> dict[str, Any]:
    """Remet la plateforme à zéro, sans toucher aux stations.

    Les stations gardent leurs données : elles sont autonomes, et leur propre
    réinitialisation est une opération qui leur appartient.
    """
    supprimees = db.reinitialiser_donnees(
        conserver_voyageurs=conserver_voyageurs)
    journal.vider()
    graphe.invalider()
    return {
        "reinitialise": True,
        "par": appelant.identite,
        "voyageurs_conserves": conserver_voyageurs,
        "lignes_supprimees": supprimees,
        "note": ("Les bases des stations ne sont pas touchées : la plateforme "
                 "n'y a aucun accès."),
    }


@routeur.post("/notifications/toutes-lues",
              summary="Marquer les notifications d'un destinataire comme lues")
def marquer_toutes_lues(destinataire: str = Body(default="*", embed=True)
                        ) -> dict[str, Any]:
    return {"destinataire": destinataire,
            "marquees": notifications.marquer_toutes_lues(destinataire)}
