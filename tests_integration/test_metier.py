# -*- coding: utf-8 -*-
"""Règles métier des stations, éprouvées sur les deux à la fois.

Les deux stations sont écrites dans deux langages et exposent deux
protocoles, mais elles tiennent les mêmes règles : capacité, quota réservé
au guichet, états du louage, échéance d'un blocage. Chaque test est donc
joué deux fois, une fois par station, à partir de ses propres opérations.

Les seuils ne sont jamais écrits en dur ici : ils sont lus dans le tableau
de bord que chaque station publie.
"""
from __future__ import annotations

import math
from typing import Any

import pytest

from tests_integration.outils import Client, attendre, identifiant

STATIONS = ("gafsa", "sfax")
TABLEAU_DE_BORD = {"gafsa": "/tableau-bord", "sfax": "/statistiques/tableau-bord"}
PREFIXE_CODE = {"gafsa": "GFS-", "sfax": "SFX-"}


@pytest.fixture(params=STATIONS, ids=STATIONS)
def station(request: pytest.FixtureRequest) -> tuple[str, Client]:
    """Les deux stations, successivement, derrière la même interface d'agent."""
    nom = request.param
    return nom, request.getfixturevalue(nom)


def regles(nom: str, client: Client) -> dict[str, Any]:
    return client.get(TABLEAU_DE_BORD[nom])["regles_metier"]


def louage_libre(client: Client, places_minimum: int = 1) -> dict[str, Any]:
    louages = client.get("/louages", parametres={"actifs_seulement": True})
    candidats = [l for l in louages
                 if l["disponibilite"]["reservable"]
                 and l["disponibilite"]["quota_en_ligne_restant"] >= places_minimum]
    if not candidats:
        pytest.fail("Aucun louage réservable : relancer avec un état neuf.")
    return max(candidats,
               key=lambda l: l["disponibilite"]["quota_en_ligne_restant"])


def louage_vide(client: Client) -> dict[str, Any]:
    """Un louage dont aucune place n'est prise.

    Les tests de quota et de capacité ont besoin d'un véhicule dont ils
    maîtrisent le remplissage ; sinon les passagers déjà installés par le
    jeu de données rendent le seuil atteint pour une autre raison que celle
    qu'on veut éprouver.
    """
    louages = client.get("/louages", parametres={"actifs_seulement": True})
    vides = [l for l in louages
             if l["disponibilite"]["reservable"]
             and l["disponibilite"]["places_libres"]
             == l["disponibilite"]["places_capacite"]]
    if not vides:
        pytest.fail("Aucun louage entièrement libre : relancer avec un état "
                    "neuf (fixture etat_neuf).")
    return vides[0]


def disponibilite(client: Client, louage_id: str) -> dict[str, Any]:
    return client.get(f"/louages/{louage_id}/disponibilite")


def reserver(client: Client, louage_id: str, nom: str, places: int = 1,
             source: str = "EN_LIGNE", cle: str | None = None):
    entetes = {"Idempotency-Key": cle} if cle else None
    return client.brut("POST", "/reservations", corps={
        "louage_id": louage_id, "nom_passager": nom, "nb_places": places,
        "source": source}, entetes=entetes)


# --------------------------------------------------------------------------- #
# Capacité
# --------------------------------------------------------------------------- #
def test_on_ne_reserve_pas_plus_de_places_qu_il_n_en_reste(
        etat_neuf: None, station: tuple[str, Client]) -> None:
    """Il ne reste qu'une place : en demander deux est refusé."""
    nom, client = station
    louage = louage_vide(client)
    while disponibilite(client, louage["id"])["places_libres"] > 1:
        client.post(f"/louages/{louage['id']}/passagers",
                    {"nom": "Passager de remplissage", "nb_places": 1})

    reponse = reserver(client, louage["id"], "Trop de Places", 2)
    assert reponse.status_code == 409, reponse.text
    assert disponibilite(client, louage["id"])["places_libres"] == 1, (
        "Une demande refusée ne doit rien consommer.")

    acceptee = reserver(client, louage["id"], "Juste une Place", 1)
    assert acceptee.status_code == 201, acceptee.text
    client.delete(f"/reservations/{acceptee.json()['code']}",
                  parametres={"motif": "Fin du test"})


def test_une_place_bloquee_sort_du_stock_disponible(
        etat_neuf: None, station: tuple[str, Client]) -> None:
    nom, client = station
    louage = louage_libre(client)
    avant = disponibilite(client, louage["id"])
    reponse = reserver(client, louage["id"], "Voyageur Bloque")
    assert reponse.status_code == 201, reponse.text
    apres = disponibilite(client, louage["id"])

    assert apres["places_libres"] == avant["places_libres"] - 1
    assert apres["places_bloquees"] == avant["places_bloquees"] + 1
    assert apres["places_capacite"] == avant["places_capacite"], (
        "Bloquer une place ne change pas la capacité du véhicule.")

    client.delete(f"/reservations/{reponse.json()['code']}",
                  parametres={"motif": "Fin du test"})
    rendu = disponibilite(client, louage["id"])
    assert rendu["places_libres"] == avant["places_libres"]


def test_le_quota_en_ligne_protege_les_voyageurs_du_guichet(
        etat_neuf: None, station: tuple[str, Client]) -> None:
    """Une part du véhicule reste pour ceux qui se présentent sur place."""
    nom, client = station
    quota = regles(nom, client)["quota_reservation_en_ligne"]
    assert 0 < quota < 1, quota

    louage = louage_vide(client)
    capacite = louage["disponibilite"]["places_capacite"]
    maximum_en_ligne = math.floor(capacite * quota)
    codes: list[str] = []
    try:
        while disponibilite(client, louage["id"])["quota_en_ligne_restant"] > 0:
            reponse = reserver(client, louage["id"],
                               f"Voyageur {len(codes) + 1}")
            assert reponse.status_code == 201, reponse.text
            codes.append(reponse.json()["code"])

        assert len(codes) == maximum_en_ligne, (
            f"{len(codes)} réservations en ligne acceptées pour un quota de "
            f"{maximum_en_ligne} places sur {capacite}.")
        etat = disponibilite(client, louage["id"])
        assert etat["quota_en_ligne_restant"] == 0

        refus = reserver(client, louage["id"], "Voyageur Hors Quota")
        assert refus.status_code == 409, refus.text
        assert etat["places_libres"] == capacite - maximum_en_ligne > 0, (
            "Le quota doit être atteint avant que le véhicule soit plein : "
            "c'est tout son objet.")
    finally:
        for code in codes:
            client.brut("DELETE", f"/reservations/{code}",
                        parametres={"motif": "Fin du test"})


def test_le_guichet_n_est_pas_limite_par_le_quota_en_ligne(
        etat_neuf: None, station: tuple[str, Client]) -> None:
    """Un voyageur présent physiquement prend une place libre, quota ou pas."""
    nom, client = station
    louage = louage_vide(client)
    codes: list[str] = []
    try:
        while disponibilite(client, louage["id"])["quota_en_ligne_restant"] > 0:
            reponse = reserver(client, louage["id"], f"En ligne {len(codes)}")
            assert reponse.status_code == 201, reponse.text
            codes.append(reponse.json()["code"])
        avant = disponibilite(client, louage["id"])
        assert avant["places_libres"] > 0

        enregistre = client.post(f"/louages/{louage['id']}/passagers",
                                 {"nom": "Passager au Guichet", "nb_places": 1})
        assert enregistre["nom"] == "Passager au Guichet"
        apres = disponibilite(client, louage["id"])
        assert apres["places_occupees"] == avant["places_occupees"] + 1
        assert apres["places_libres"] == avant["places_libres"] - 1
    finally:
        for code in codes:
            client.brut("DELETE", f"/reservations/{code}",
                        parametres={"motif": "Fin du test"})


def test_l_etat_passe_a_presque_complet_au_seuil_publie(
        etat_neuf: None, station: tuple[str, Client]) -> None:
    nom, client = station
    seuil = regles(nom, client)["seuil_presque_complet"]
    louage = louage_libre(client)
    assert louage["etat"] == "EN_REMPLISSAGE"

    while True:
        etat = disponibilite(client, louage["id"])
        if etat["places_libres"] <= seuil:
            break
        client.post(f"/louages/{louage['id']}/passagers",
                    {"nom": f"Passager {etat['places_occupees'] + 1}",
                     "nb_places": 1})

    final = client.get(f"/louages/{louage['id']}")
    assert final["etat"] in ("PRESQUE_COMPLET", "PRET_A_PARTIR"), (
        f"État {final['etat']} avec {final['disponibilite']['places_libres']} "
        f"place(s) libre(s) pour un seuil de {seuil}.")


# --------------------------------------------------------------------------- #
# Cycle de vie du louage
# --------------------------------------------------------------------------- #
def test_un_louage_incomplet_ne_part_pas_sans_decision_explicite(
        etat_neuf: None, station: tuple[str, Client]) -> None:
    nom, client = station
    louage = louage_libre(client)
    reponse = client.brut("POST", f"/louages/{louage['id']}/depart",
                          corps={"force": False, "motif": None})
    assert reponse.status_code == 409, reponse.text


def test_le_depart_force_exige_le_minimum_de_passagers_publie(
        etat_neuf: None, station: tuple[str, Client]) -> None:
    """Le départ anticipé est possible, mais pas à n'importe quel prix."""
    nom, client = station
    taux = regles(nom, client)["occupation_min_depart_force"]
    louage = louage_libre(client)
    capacite = louage["disponibilite"]["places_capacite"]
    minimum = max(1, math.ceil(capacite * taux))

    refus = client.brut("POST", f"/louages/{louage['id']}/depart",
                        corps={"force": True, "motif": "Trop tôt"})
    assert refus.status_code == 409, refus.text
    assert str(minimum) in refus.text, (
        "Le refus doit dire combien de passagers sont requis.")

    while disponibilite(client, louage["id"])["places_occupees"] < minimum:
        client.post(f"/louages/{louage['id']}/passagers",
                    {"nom": "Passager Minimum", "nb_places": 1})

    accepte = client.post(f"/louages/{louage['id']}/depart",
                          {"force": True, "motif": "Attente trop longue"})
    assert accepte
    parti = client.get(f"/louages/{louage['id']}")
    assert parti["etat"] == "EN_TRAJET"
    assert parti["depart_le"]


def test_un_louage_parti_n_accepte_plus_personne(
        etat_neuf: None, station: tuple[str, Client]) -> None:
    nom, client = station
    taux = regles(nom, client)["occupation_min_depart_force"]
    louage = louage_libre(client)
    minimum = max(1, math.ceil(louage["disponibilite"]["places_capacite"] * taux))
    while disponibilite(client, louage["id"])["places_occupees"] < minimum:
        client.post(f"/louages/{louage['id']}/passagers",
                    {"nom": "Passager", "nb_places": 1})
    client.post(f"/louages/{louage['id']}/depart",
                {"force": True, "motif": "Départ pour le test"})

    passager = client.brut("POST", f"/louages/{louage['id']}/passagers",
                           corps={"nom": "Trop Tard", "nb_places": 1})
    assert passager.status_code == 409, passager.text
    reservation = reserver(client, louage["id"], "Trop Tard Aussi")
    assert reservation.status_code == 409, reservation.text


def test_un_louage_declare_indisponible_sort_de_la_file(
        etat_neuf: None, station: tuple[str, Client]) -> None:
    nom, client = station
    louage = louage_libre(client)
    client.post(f"/louages/{louage['id']}/indisponible", None,
                parametres={"motif": "Panne mécanique du véhicule"})
    apres = client.get(f"/louages/{louage['id']}")
    assert apres["etat"] == "INDISPONIBLE"
    assert apres["disponibilite"]["reservable"] is False
    refus = reserver(client, louage["id"], "Voyageur Malchanceux")
    assert refus.status_code == 409, refus.text


# --------------------------------------------------------------------------- #
# Cycle de vie d'une réservation
# --------------------------------------------------------------------------- #
def test_le_check_in_exige_une_reservation_confirmee(
        etat_neuf: None, station: tuple[str, Client]) -> None:
    nom, client = station
    louage = louage_libre(client)
    code = reserver(client, louage["id"], "Voyageur Check-in").json()["code"]
    try:
        trop_tot = client.brut("POST", f"/reservations/{code}/check-in")
        assert trop_tot.status_code == 409, trop_tot.text

        client.patch(f"/reservations/{code}", {"action": "CONFIRMER"})
        arrive = client.post(f"/reservations/{code}/check-in")
        assert arrive["etat"] == "CHECK_IN_EFFECTUE"

        # Le voyageur présent occupe désormais une place, il n'est plus
        # simplement attendu.
        etat = disponibilite(client, louage["id"])
        assert etat["places_occupees"] >= 1
    finally:
        client.brut("DELETE", f"/reservations/{code}",
                    parametres={"motif": "Fin du test"})


def test_le_code_de_reservation_suit_le_format_de_la_station(
        etat_neuf: None, station: tuple[str, Client]) -> None:
    nom, client = station
    louage = louage_libre(client)
    code = reserver(client, louage["id"], "Voyageur Code").json()["code"]
    assert code.startswith(PREFIXE_CODE[nom]), code
    assert len(code) == len(PREFIXE_CODE[nom]) + 6
    client.delete(f"/reservations/{code}", parametres={"motif": "Fin du test"})


def test_une_place_bloquee_expire_et_revient_au_stock(
        etat_neuf: None, horloge_reelle: None, station: tuple[str, Client],
        administration: Client) -> None:
    """L'échéance d'un blocage est tenue, et la place revient à la station.

    Le temps est avancé par l'horloge simulée, que la plateforme propage aux
    trois services ; la station balaie ensuite ses échéances par sa propre
    opération d'administration.
    """
    from datetime import datetime, timedelta, timezone

    nom, client = station
    duree = regles(nom, client)["duree_blocage_secondes"]
    louage = louage_libre(client)
    avant = disponibilite(client, louage["id"])
    code = reserver(client, louage["id"], "Voyageur Pressé").json()["code"]
    assert client.get(f"/reservations/{code}")["etat"] == "TEMPORAIRE"

    plus_tard = datetime.now(timezone.utc) + timedelta(seconds=duree + 60)
    administration.post("/admin/horloge", {
        "reference_simulee": plus_tard.isoformat(), "vitesse": 1.0,
        "propager": True})
    administration.post("/admin/stations/balayer-expirations")

    expiree = attendre(
        lambda: client.get(f"/reservations/{code}")["etat"] == "EXPIREE",
        message="la place bloquée n'a pas expiré")
    assert expiree
    apres = disponibilite(client, louage["id"])
    assert apres["places_libres"] == avant["places_libres"], (
        "Une place expirée doit redevenir disponible.")
