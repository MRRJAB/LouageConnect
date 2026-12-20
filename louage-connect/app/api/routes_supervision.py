# -*- coding: utf-8 -*-
"""Supervision technique : observer les services Web réellement appelés.

Ce routeur alimente le tableau de bord technique. Il n'invente rien : tout ce
qu'il expose est soit le journal des appels effectivement émis, soit l'état
des adaptateurs, soit le résultat d'un appel aux stations réalisé à l'instant
de la demande.

La consultation reste ouverte sur le réseau local : elle ne révèle aucun
secret (les clés sont masquées à l'enregistrement) et c'est elle qui rend la
démonstration vérifiable.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Header, Query

from app.adaptateurs import fabrique
from app.core import clock, journal
from app.core.config import PARAMETRES
from app.services import (
    consultation,
    demande,
    diffusion,
    evenements,
    graphe,
    notifications,
    saga,
    voyages,
)

routeur = APIRouter(prefix="/supervision", tags=["Supervision technique"])


# --------------------------------------------------------------------------- #
# Journal des appels de services Web
# --------------------------------------------------------------------------- #
@routeur.get("/appels", summary="Derniers appels de services Web émis")
def appels(limite: int = Query(default=100, ge=1, le=1000),
           station_id: Optional[str] = Query(default=None),
           correlation_id: Optional[str] = Query(default=None),
           succes: Optional[bool] = Query(default=None),
           avec_corps: bool = Query(
               default=False,
               description="Inclut les enveloppes SOAP et corps JSON tronqués.")
           ) -> dict[str, Any]:
    appels_consignes = journal.derniers(
        limite=limite, station_id=station_id, correlation_id=correlation_id,
        succes=succes, avec_corps=avec_corps)
    return {
        "horodatage": clock.iso(),
        "nb_appels": len(appels_consignes),
        "corps_journalises": PARAMETRES.journal_corps,
        "appels": appels_consignes,
    }


@routeur.get("/appels/statistiques",
             summary="Indicateurs des appels de services Web")
def statistiques_appels() -> dict[str, Any]:
    return {"horodatage": clock.iso(), **journal.statistiques()}


@routeur.get("/correlations/{correlation_id}",
             summary="Trace complète d'une corrélation")
def trace(correlation_id: str,
          avec_corps: bool = Query(default=True)) -> dict[str, Any]:
    """Tous les appels d'une même opération, du plus ancien au plus récent.

    C'est la pièce qui rend l'orchestration lisible : un identifiant unique
    traverse la plateforme et les deux stations, protocoles confondus.
    """
    appels_consignes = journal.derniers(limite=500,
                                        correlation_id=correlation_id,
                                        avec_corps=avec_corps)
    appels_consignes.reverse()
    protocoles = sorted({a["protocole"] for a in appels_consignes})
    stations = sorted({a["station_id"] for a in appels_consignes})
    duree = sum(a["duree_ms"] for a in appels_consignes)
    return {
        "correlation_id": correlation_id,
        "nb_appels": len(appels_consignes),
        "protocoles": protocoles,
        "stations": stations,
        "duree_cumulee_ms": round(duree, 2),
        "echecs": sum(1 for a in appels_consignes if not a["succes"]),
        "appels": appels_consignes,
    }


# --------------------------------------------------------------------------- #
# Intégration, stations et contrats
# --------------------------------------------------------------------------- #
@routeur.get("/integration",
             summary="Stations déclarées, adaptateurs et disjoncteurs")
def integration() -> dict[str, Any]:
    etat = fabrique.etat_integration()
    etat["horodatage"] = clock.iso()
    etat["note"] = (
        "Le catalogue est un fichier de configuration statique : aucun "
        "annuaire dynamique, aucune découverte automatique de services.")
    return etat


@routeur.get("/stations", summary="Santé des stations, mesurée maintenant")
def stations(x_correlation_id: Optional[str] = Header(default=None)
             ) -> dict[str, Any]:
    return consultation.sante_stations(correlation_id=x_correlation_id)


@routeur.get("/contrats", summary="Contrats WSDL/OpenAPI réellement publiés")
def contrats() -> dict[str, Any]:
    return consultation.contrats()


@routeur.get("/graphe", summary="Graphe des liaisons construit depuis les stations")
def graphe_reseau(rafraichir: bool = Query(default=False)) -> dict[str, Any]:
    reseau = graphe.obtenir(rafraichir=rafraichir)
    resume = reseau.resume()
    resume["distances_en_segments"] = {
        ville: reseau.distances_en_segments(ville)
        for ville in sorted(reseau.villes)
    }
    resume["note"] = (
        "Chaque arête provient de l'opération « trajets » d'une station : le "
        "graphe n'est pas configuré, il est découvert à l'appel.")
    return resume


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #
@routeur.get("/workflows", summary="Workflows d'orchestration exécutés")
def workflows(limite: int = Query(default=30, ge=1, le=200),
              etat: Optional[str] = Query(default=None)) -> dict[str, Any]:
    return voyages.mes_voyages(voyageur_id=None, limite=limite, etat=etat)


@routeur.get("/workflows/{workflow_id}",
             summary="Détail d'un workflow, étapes et compensations")
def detail_workflow(workflow_id: str,
                    rafraichir: bool = Query(default=False)) -> dict[str, Any]:
    donnees = saga.etat_workflow(workflow_id, rafraichir=rafraichir)
    donnees["appels"] = journal.derniers(
        limite=200, correlation_id=donnees.get("correlation_id"),
        avec_corps=False)
    donnees["appels"].reverse()
    return donnees


@routeur.get("/saga", summary="Indicateurs de l'orchestration Saga")
def statistiques_saga() -> dict[str, Any]:
    return {"horodatage": clock.iso(), **saga.statistiques()}


# --------------------------------------------------------------------------- #
# Événements, notifications, demande
# --------------------------------------------------------------------------- #
@routeur.get("/evenements", summary="Événements reçus des stations")
def liste_evenements(limite: int = Query(default=100, ge=1, le=500),
                     station_id: Optional[str] = Query(default=None),
                     type_evenement: Optional[str] = Query(default=None)
                     ) -> dict[str, Any]:
    recus = evenements.lister(limite=limite, station_id=station_id,
                              type_evenement=type_evenement)
    return {"horodatage": clock.iso(), "nb_evenements": len(recus),
            "evenements": recus}


@routeur.get("/evenements/statistiques",
             summary="Réception des événements, doublons compris")
def statistiques_evenements() -> dict[str, Any]:
    return {"horodatage": clock.iso(), **evenements.statistiques()}


@routeur.get("/notifications/statistiques",
             summary="Notifications publiées par la plateforme")
def statistiques_notifications() -> dict[str, Any]:
    return {"horodatage": clock.iso(), **notifications.statistiques()}


@routeur.get("/demande", summary="Analyse de la demande observée")
def analyse_demande(limite_paires: int = Query(default=15, ge=1, le=100)
                    ) -> dict[str, Any]:
    return demande.statistiques(limite_paires=limite_paires)


@routeur.get("/demande/liaisons-a-renforcer",
             summary="Liaisons où la demande n'est pas satisfaite")
def liaisons_a_renforcer(minimum_intentions: int = Query(default=3, ge=1)
                         ) -> dict[str, Any]:
    return demande.liaisons_a_renforcer(minimum_intentions=minimum_intentions)


@routeur.get("/demande/planification",
             summary="Besoin en véhicules déduit des intentions datées")
def planification_demande(
        capacite_vehicule: int = Query(
            ge=1, le=20,
            description="Capacité d'un véhicule, lue par l'appelant chez sa "
                        "station : la plateforme ne la devine pas."),
        ville_depart: Optional[str] = Query(default=None),
        minimum_places: int = Query(default=1, ge=1)) -> dict[str, Any]:
    return demande.planification(capacite_vehicule=capacite_vehicule,
                                 ville_depart=ville_depart,
                                 minimum_places=minimum_places)


@routeur.get("/departs", summary="Départs observés par les stations")
def departs(station_id: Optional[str] = Query(default=None),
            destination: Optional[str] = Query(default=None),
            limite: int = Query(default=50, ge=1, le=500)) -> dict[str, Any]:
    return consultation.departs(station_id=station_id, destination=destination,
                                limite=limite)


@routeur.get("/temps-reel", summary="État de la diffusion temps réel")
def temps_reel() -> dict[str, Any]:
    return {"horodatage": clock.iso(), **diffusion.DIFFUSEUR.etat(),
            "dernier_identifiant_notification":
                notifications.dernier_identifiant()}
