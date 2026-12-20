# -*- coding: utf-8 -*-
"""Tests du graphe de transport et du classement des itinéraires.

Le graphe est construit ici à la main, avec les mêmes objets que ceux issus
des services Web : la logique de parcours est ainsi vérifiée sans dépendre des
stations.
"""
from __future__ import annotations

import pytest

from app.core import clock
from app.modele.commun import Trajet
from app.modele.itineraire import (
    ESTIME,
    NON_GARANTI,
    RESERVABLE,
    Itineraire,
    Segment,
)
from app.services import graphe as module_graphe
from app.services import recherche


def trajet(station: str, depart: str, arrivee: str, duree: int,
           tarif: float = 10.0, file: int = 1, places: int = 4) -> Trajet:
    return Trajet(id=f"{station}:{depart}-{arrivee}", station_id=station,
                  ville_depart=depart, ville_arrivee=arrivee,
                  distance_km=duree * 1.1, duree_minutes=duree,
                  tarif_dt=tarif, louages_en_file=file,
                  places_disponibles_immediates=places)


@pytest.fixture
def reseau() -> module_graphe.Graphe:
    """Réseau d'essai : Gabès n'est atteignable depuis Gafsa que via Sfax."""
    g = module_graphe.Graphe(construit_le=clock.iso())
    for t in (
        trajet("gafsa", "Gafsa", "Sfax", 150, 15.0),
        trajet("gafsa", "Gafsa", "Tunis", 270, 28.0),
        trajet("gafsa", "Gafsa", "Tozeur", 80, 8.0),
        trajet("sfax", "Sfax", "Gabès", 120, 12.0),
        trajet("sfax", "Sfax", "Tunis", 210, 22.0),
        trajet("sfax", "Sfax", "Sousse", 100, 11.0),
        # Monastir n'est desservie que depuis Sousse : trois segments depuis
        # Gafsa, donc hors de la limite d'une correspondance.
        trajet("sousse", "Sousse", "Monastir", 30, 3.0),
    ):
        g.ajouter(t)
    g.stations_interrogees = ["gafsa", "sfax"]
    return g


# --------------------------------------------------------------------------- #
# Structure
# --------------------------------------------------------------------------- #
def test_sommets_et_aretes(reseau: module_graphe.Graphe) -> None:
    assert reseau.nb_aretes() == 7
    assert reseau.villes == {"Gafsa", "Sfax", "Tunis", "Tozeur", "Gabès",
                             "Sousse", "Monastir"}
    assert len(reseau.aretes_depuis("Gafsa")) == 3
    assert reseau.aretes_depuis("Gabès") == []     # terminus du réseau


def test_normalisation_des_noms(reseau: module_graphe.Graphe) -> None:
    assert reseau.normaliser("  gafsa ") == "Gafsa"
    assert reseau.normaliser("GABÈS") == "Gabès"
    assert reseau.normaliser("Bizerte") is None


# --------------------------------------------------------------------------- #
# Chemins
# --------------------------------------------------------------------------- #
def test_chemin_direct(reseau: module_graphe.Graphe) -> None:
    chemins = reseau.chemins("Gafsa", "Sfax")
    assert len(chemins) == 1
    assert [a.arrivee for a in chemins[0]] == ["Sfax"]


def test_correspondance_obligatoire(reseau: module_graphe.Graphe) -> None:
    """Gafsa → Gabès n'existe pas en direct : la plateforme le compose."""
    chemins = reseau.chemins("Gafsa", "Gabès")
    assert len(chemins) == 1
    assert [a.depart for a in chemins[0]] == ["Gafsa", "Sfax"]
    assert [a.arrivee for a in chemins[0]] == ["Sfax", "Gabès"]


def test_direct_et_compose_proposes(reseau: module_graphe.Graphe) -> None:
    chemins = reseau.chemins("Gafsa", "Tunis")
    assert len(chemins) == 2
    assert len(chemins[0]) == 1          # les directs d'abord
    assert len(chemins[1]) == 2


def test_limite_de_correspondances(reseau: module_graphe.Graphe) -> None:
    """Monastir demande deux correspondances : hors de la limite par défaut.

    La limite est une règle de la plateforme, pas une limite du graphe : en
    l'élargissant, le chemin apparaît.
    """
    assert reseau.chemins("Gafsa", "Monastir", correspondances_max=1) == []
    chemins = reseau.chemins("Gafsa", "Monastir", correspondances_max=2)
    assert len(chemins) == 1
    assert [a.arrivee for a in chemins[0]] == ["Sfax", "Sousse", "Monastir"]

    # Une correspondance suffit en revanche pour Sousse.
    une = reseau.chemins("Gafsa", "Sousse", correspondances_max=1)
    assert len(une) == 1
    assert [a.arrivee for a in une[0]] == ["Sfax", "Sousse"]


def test_aucun_chemin_vers_une_ville_sans_arrivee(
        reseau: module_graphe.Graphe) -> None:
    assert reseau.chemins("Gabès", "Gafsa") == []


def test_depart_et_arrivee_identiques(reseau: module_graphe.Graphe) -> None:
    assert reseau.chemins("Sfax", "Sfax") == []


def test_aucun_cycle_dans_les_chemins(reseau: module_graphe.Graphe) -> None:
    """Un chemin ne repasse jamais par une ville déjà visitée."""
    g = module_graphe.Graphe(construit_le=clock.iso())
    g.ajouter(trajet("a", "X", "Y", 60))
    g.ajouter(trajet("b", "Y", "X", 60))
    g.ajouter(trajet("b", "Y", "Z", 60))
    chemins = g.chemins("X", "Z", correspondances_max=1)
    assert len(chemins) == 1
    for chemin in chemins:
        villes = [chemin[0].depart] + [a.arrivee for a in chemin]
        assert len(villes) == len(set(villes))


# --------------------------------------------------------------------------- #
# Parcours en largeur et diagnostic
# --------------------------------------------------------------------------- #
def test_distances_en_segments(reseau: module_graphe.Graphe) -> None:
    distances = reseau.distances_en_segments("Gafsa")
    assert distances["Gafsa"] == 0
    assert distances["Sfax"] == 1
    assert distances["Gabès"] == 2
    assert distances["Sousse"] == 2


def test_villes_atteignables_dans_la_limite(
        reseau: module_graphe.Graphe) -> None:
    atteignables = reseau.villes_atteignables("Gafsa", correspondances_max=1)
    assert set(atteignables) == {"Sfax", "Tunis", "Tozeur", "Gabès", "Sousse"}
    assert "Monastir" not in atteignables
    directes = reseau.villes_atteignables("Gafsa", correspondances_max=0)
    assert set(directes) == {"Sfax", "Tunis", "Tozeur"}


def test_resume_expose_la_provenance(reseau: module_graphe.Graphe) -> None:
    resume = reseau.resume()
    assert resume["nb_trajets"] == 7
    assert resume["stations_interrogees"] == ["gafsa", "sfax"]
    # Chaque trajet indique la station qui l'a publié.
    assert all(t["station_id"] for t in resume["trajets"])


# --------------------------------------------------------------------------- #
# Classement des itinéraires
# --------------------------------------------------------------------------- #
def segment(garantie: str = RESERVABLE, attente: float | None = 30.0,
            duree: int = 150) -> Segment:
    return Segment(rang=1, station_id="gafsa", protocole="SOAP",
                   ville_depart="Gafsa", ville_arrivee="Sfax",
                   duree_minutes=duree, distance_km=160.0, tarif_dt=15.0,
                   garantie=garantie, louage_id="gafsa:1",
                   places_reservables=4 if garantie == RESERVABLE else 0,
                   attente_minutes=attente)


def itineraire(identifiant: str, tarif: float, duree_totale: float | None,
               correspondances: int = 0, garantie: str = RESERVABLE,
               attente: float | None = 30.0) -> Itineraire:
    return Itineraire(
        id=identifiant, ville_depart="Gafsa", ville_arrivee="Tunis",
        type="DIRECT" if correspondances == 0 else "COMPOSE",
        segments=[segment(garantie, attente)], garantie=garantie,
        tarif_total_dt=tarif, duree_trajet_minutes=200,
        distance_totale_km=300.0, nb_correspondances=correspondances,
        attente_initiale_minutes=attente, duree_totale_minutes=duree_totale,
        reservable_integralement=(garantie == RESERVABLE))


def test_tri_rapide() -> None:
    lent = itineraire("lent", 10.0, 400.0)
    vif = itineraire("vif", 30.0, 250.0)
    assert [i.id for i in recherche.classer([lent, vif], "RAPIDE")] == \
        ["vif", "lent"]


def test_tri_economique() -> None:
    cher = itineraire("cher", 40.0, 200.0)
    bon = itineraire("bon", 18.0, 400.0)
    assert [i.id for i in recherche.classer([cher, bon], "ECONOMIQUE")] == \
        ["bon", "cher"]


def test_tri_direct_privilegie_le_sans_correspondance() -> None:
    compose = itineraire("compose", 10.0, 200.0, correspondances=1)
    direct = itineraire("direct", 30.0, 300.0, correspondances=0)
    assert [i.id for i in recherche.classer([compose, direct], "DIRECT")] == \
        ["direct", "compose"]


def test_tri_equilibre_prefere_la_surete() -> None:
    """Un itinéraire réservable passe devant un itinéraire seulement estimé."""
    estime = itineraire("estime", 10.0, 180.0, garantie=ESTIME)
    sur = itineraire("sur", 35.0, 320.0, garantie=RESERVABLE)
    assert [i.id for i in recherche.classer([estime, sur], "EQUILIBRE")] == \
        ["sur", "estime"]


def test_duree_inconnue_classee_en_dernier() -> None:
    """Un itinéraire sans durée estimable ne passe jamais devant les autres."""
    inconnu = itineraire("inconnu", 5.0, None, garantie=NON_GARANTI,
                         attente=None)
    connu = itineraire("connu", 50.0, 600.0)
    assert [i.id for i in recherche.classer([inconnu, connu], "RAPIDE")] == \
        ["connu", "inconnu"]


def test_tri_inconnu_refuse() -> None:
    from app.core.errors import RequeteInvalide
    with pytest.raises(RequeteInvalide):
        recherche.classer([itineraire("a", 1.0, 1.0)], "AU_HASARD")


# --------------------------------------------------------------------------- #
# Segments
# --------------------------------------------------------------------------- #
def test_segment_reservable_exige_des_places() -> None:
    assert segment(RESERVABLE).reservable is True
    sans_place = segment(RESERVABLE)
    sans_place.places_reservables = 0
    assert sans_place.reservable is False
    assert segment(ESTIME).reservable is False


def test_duree_totale_segment_inconnue_sans_estimation() -> None:
    assert segment(attente=None).duree_totale_minutes is None
    assert segment(attente=20.0, duree=100).duree_totale_minutes == 120.0
