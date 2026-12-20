# -*- coding: utf-8 -*-
"""Fabrique d'adaptateurs : du catalogue vers des clients de services Web.

C'est le seul endroit du projet qui associe un protocole à une implémentation.
Ajouter une station partenaire parlant SOAP ou REST ne demande qu'une entrée
dans ``config/stations.yaml`` ; ajouter un protocole nouveau ne demande qu'un
adaptateur et une ligne dans :data:`IMPLEMENTATIONS`.
"""
from __future__ import annotations

import threading
from typing import Any, Iterator, Optional

from app.adaptateurs.base import (
    CLE_ADMIN,
    AdaptateurStation,
    Identite,
    etat_disjoncteurs,
)
from app.adaptateurs.rest import AdaptateurRest
from app.adaptateurs.soap import AdaptateurSoap
from app.core import catalogue as module_catalogue
from app.core.catalogue import Catalogue, StationPartenaire
from app.core.errors import RequeteInvalide

#: Protocole déclaré dans le catalogue -> adaptateur correspondant.
IMPLEMENTATIONS: dict[str, type[AdaptateurStation]] = {
    "SOAP": AdaptateurSoap,
    "REST": AdaptateurRest,
}

_verrou = threading.Lock()
_catalogue: Optional[Catalogue] = None
_adaptateurs: dict[str, AdaptateurStation] = {}


# --------------------------------------------------------------------------- #
# Catalogue
# --------------------------------------------------------------------------- #
def catalogue() -> Catalogue:
    """Catalogue chargé une fois pour toute la durée du processus."""
    global _catalogue
    with _verrou:
        if _catalogue is None:
            from app.core.config import PARAMETRES
            _catalogue = module_catalogue.charger(PARAMETRES.chemin_catalogue)
        return _catalogue


def recharger_catalogue() -> Catalogue:
    """Relit le fichier de configuration et oublie les adaptateurs en cache."""
    global _catalogue
    with _verrou:
        _catalogue = None
        _adaptateurs.clear()
    AdaptateurSoap.oublier_clients()
    return catalogue()


# --------------------------------------------------------------------------- #
# Adaptateurs
# --------------------------------------------------------------------------- #
def pour_station(station: StationPartenaire | str,
                 identite: Optional[Identite] = None) -> AdaptateurStation:
    """Adaptateur d'une station, construit selon son protocole déclaré."""
    if isinstance(station, str):
        station = catalogue().station(station)

    implementation = IMPLEMENTATIONS.get(station.protocole)
    if implementation is None:
        raise RequeteInvalide(
            f"Aucun adaptateur disponible pour le protocole "
            f"« {station.protocole} » de la station « {station.id} ».",
            {"protocoles_pris_en_charge": sorted(IMPLEMENTATIONS)})

    if identite is not None:
        # Identité particulière : adaptateur dédié, non mis en cache.
        return implementation(station, identite)

    with _verrou:
        existant = _adaptateurs.get(station.id)
        if existant is None:
            existant = implementation(station)
            _adaptateurs[station.id] = existant
        return existant


def pour_administration(station: StationPartenaire | str) -> AdaptateurStation:
    """Adaptateur présentant l'identité d'exploitation de la station.

    Réservé aux opérations d'administration et de simulation (horloge,
    départs, passagers présents). Les appels métier de la plateforme
    utilisent la clé de service, jamais celle-ci.
    """
    if isinstance(station, str):
        station = catalogue().station(station)
    return pour_station(station, Identite(
        CLE_ADMIN, station.authentification_admin().cle()))


def pour_identifiant(identifiant_global: str) -> tuple[AdaptateurStation, str]:
    """Adaptateur et identifiant local correspondant à « gafsa:12 »."""
    station, local = catalogue().pour_identifiant(identifiant_global)
    return pour_station(station), local


def toutes(actives_seulement: bool = True) -> list[AdaptateurStation]:
    """Un adaptateur par station déclarée."""
    return [pour_station(station)
            for station in catalogue().toutes(actives_seulement)]


def iterer(actives_seulement: bool = True) -> Iterator[AdaptateurStation]:
    for station in catalogue().toutes(actives_seulement):
        yield pour_station(station)


def oublier(station_id: Optional[str] = None) -> None:
    """Oublie les adaptateurs en cache (après redémarrage d'une station).

    Nécessaire pour le client SOAP, qui conserve le WSDL analysé au premier
    appel : si la station redémarre avec un contrat modifié, il faut le relire.
    """
    with _verrou:
        if station_id:
            adaptateur = _adaptateurs.pop(station_id, None)
            if adaptateur is not None and hasattr(adaptateur, "fermer"):
                adaptateur.fermer()  # type: ignore[attr-defined]
        else:
            for adaptateur in _adaptateurs.values():
                if hasattr(adaptateur, "fermer"):
                    adaptateur.fermer()  # type: ignore[attr-defined]
            _adaptateurs.clear()
    AdaptateurSoap.oublier_clients()


def etat_integration() -> dict[str, Any]:
    """Vue d'ensemble de l'intégration, sans appeler les stations.

    Utile au tableau de bord technique : ce qui est déclaré, l'adaptateur
    retenu pour chaque station, et l'état courant des disjoncteurs.
    """
    disjoncteurs = etat_disjoncteurs()
    stations = []
    for station in catalogue().toutes(actives_seulement=False):
        implementation = IMPLEMENTATIONS.get(station.protocole)
        stations.append({
            **station.resume(),
            "adaptateur": implementation.__name__ if implementation else None,
            "disjoncteur": disjoncteurs.get(station.id),
        })
    return {
        "version_catalogue": catalogue().version,
        "fichier_catalogue": str(catalogue().chemin),
        "annuaire_dynamique": False,
        "protocoles_pris_en_charge": sorted(IMPLEMENTATIONS),
        "stations": stations,
    }
