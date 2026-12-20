# -*- coding: utf-8 -*-
"""Concurrence : la dernière place ne peut être vendue qu'une fois.

Les demandes partent réellement en parallèle, depuis plusieurs fils
d'exécution et plusieurs connexions HTTP distinctes. Ce qui est vérifié,
c'est l'état final **chez la station** : le nombre de places prises, pas
seulement le nombre de réponses en succès.
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest

from tests_integration.outils import ADRESSES, Client, identifiant

NB_CONCURRENTS = 6


def _une_place_restante(client: Client) -> dict[str, Any]:
    """Prépare un louage où il ne reste qu'une seule place libre."""
    louages = client.get("/louages", parametres={"actifs_seulement": True})
    vides = [l for l in louages
             if l["disponibilite"]["reservable"]
             and l["disponibilite"]["places_libres"]
             == l["disponibilite"]["places_capacite"]]
    if not vides:
        pytest.fail("Aucun louage entièrement libre : état neuf requis.")
    louage = vides[0]
    while client.get(f"/louages/{louage['id']}/disponibilite")["places_libres"] > 1:
        client.post(f"/louages/{louage['id']}/passagers",
                    {"nom": "Passager de remplissage", "nb_places": 1})
    return client.get(f"/louages/{louage['id']}")


def _en_parallele(travail, nombre: int) -> list[Any]:
    """Lance `nombre` appels aussi simultanés que possible."""
    depart = threading.Barrier(nombre)

    def executer(indice: int) -> Any:
        depart.wait()          # tous les fils partent ensemble
        return travail(indice)

    with ThreadPoolExecutor(max_workers=nombre) as pool:
        return list(pool.map(executer, range(nombre)))


# --------------------------------------------------------------------------- #
# Course à la dernière place, directement sur une station
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("nom_station", ["gafsa", "sfax"])
def test_une_seule_reservation_gagne_la_derniere_place(
        etat_neuf: None, request: pytest.FixtureRequest,
        nom_station: str) -> None:
    client: Client = request.getfixturevalue(nom_station)
    louage = _une_place_restante(client)
    base = ADRESSES.gafsa if nom_station == "gafsa" else ADRESSES.sfax
    prefixe = "/agent" if nom_station == "gafsa" else ""

    def demander(indice: int):
        """Chaque concurrent a sa propre connexion, comme deux navigateurs."""
        concurrent = Client(base, prefixe=prefixe)
        concurrent.jeton = client.jeton
        try:
            return concurrent.brut("POST", "/reservations", corps={
                "louage_id": louage["id"],
                "nom_passager": f"Concurrent {indice}",
                "nb_places": 1, "source": "EN_LIGNE"})
        finally:
            concurrent.fermer()

    reponses = _en_parallele(demander, NB_CONCURRENTS)
    succes = [r for r in reponses if r.status_code == 201]
    refus = [r for r in reponses if r.status_code == 409]

    assert len(succes) == 1, (
        f"{len(succes)} réservations acceptées pour une seule place : "
        f"{[r.status_code for r in reponses]}")
    assert len(refus) == NB_CONCURRENTS - 1, [r.status_code for r in reponses]

    etat = client.get(f"/louages/{louage['id']}/disponibilite")
    assert etat["places_libres"] == 0
    assert etat["places_bloquees"] == 1, (
        "La station a enregistré plus d'une place pour la même dernière place.")

    client.delete(f"/reservations/{succes[0].json()['code']}",
                  parametres={"motif": "Fin du test"})


@pytest.mark.parametrize("nom_station", ["gafsa", "sfax"])
def test_guichet_et_reservation_en_ligne_ne_vendent_pas_la_meme_place(
        etat_neuf: None, request: pytest.FixtureRequest,
        nom_station: str) -> None:
    """Un voyageur au guichet et un voyageur en ligne, au même instant."""
    client: Client = request.getfixturevalue(nom_station)
    louage = _une_place_restante(client)
    base = ADRESSES.gafsa if nom_station == "gafsa" else ADRESSES.sfax
    prefixe = "/agent" if nom_station == "gafsa" else ""

    def demander(indice: int):
        concurrent = Client(base, prefixe=prefixe)
        concurrent.jeton = client.jeton
        try:
            if indice % 2 == 0:
                return ("guichet", concurrent.brut(
                    "POST", f"/louages/{louage['id']}/passagers",
                    corps={"nom": f"Guichet {indice}", "nb_places": 1}))
            return ("en-ligne", concurrent.brut("POST", "/reservations", corps={
                "louage_id": louage["id"], "nom_passager": f"En ligne {indice}",
                "nb_places": 1, "source": "EN_LIGNE"}))
        finally:
            concurrent.fermer()

    resultats = _en_parallele(demander, 4)
    succes = [(canal, r) for canal, r in resultats if r.status_code in (200, 201)]
    assert len(succes) == 1, (
        f"{len(succes)} acceptations pour une seule place : "
        f"{[(c, r.status_code) for c, r in resultats]}")

    etat = client.get(f"/louages/{louage['id']}/disponibilite")
    assert etat["places_libres"] == 0
    assert etat["places_bloquees"] + etat["places_occupees"] >= 1


# --------------------------------------------------------------------------- #
# Idempotence sous concurrence
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("nom_station", ["gafsa", "sfax"])
def test_la_meme_cle_envoyee_en_parallele_ne_cree_qu_une_place(
        etat_neuf: None, request: pytest.FixtureRequest,
        nom_station: str) -> None:
    """Le double envoi simultané : un seul effet, une seule place."""
    client: Client = request.getfixturevalue(nom_station)
    louages = client.get("/louages", parametres={"actifs_seulement": True})
    louage = max(louages,
                 key=lambda l: l["disponibilite"]["quota_en_ligne_restant"])
    avant = client.get(f"/louages/{louage['id']}/disponibilite")
    cle = identifiant("idem-parallele")
    base = ADRESSES.gafsa if nom_station == "gafsa" else ADRESSES.sfax
    prefixe = "/agent" if nom_station == "gafsa" else ""

    def demander(_: int):
        concurrent = Client(base, prefixe=prefixe)
        concurrent.jeton = client.jeton
        try:
            return concurrent.brut("POST", "/reservations", corps={
                "louage_id": louage["id"], "nom_passager": "Voyageur Unique",
                "nb_places": 1, "source": "EN_LIGNE"},
                entetes={"Idempotency-Key": cle})
        finally:
            concurrent.fermer()

    reponses = _en_parallele(demander, NB_CONCURRENTS)
    acceptees = [r for r in reponses if r.status_code in (200, 201)]
    assert acceptees, [r.status_code for r in reponses]
    codes = {r.json()["code"] for r in acceptees}
    assert len(codes) == 1, f"Plusieurs réservations créées : {codes}"

    apres = client.get(f"/louages/{louage['id']}/disponibilite")
    assert apres["places_libres"] == avant["places_libres"] - 1, (
        "Une seule place doit avoir été consommée.")

    client.delete(f"/reservations/{codes.pop()}",
                  parametres={"motif": "Fin du test"})


# --------------------------------------------------------------------------- #
# Concurrence vue de la plateforme
# --------------------------------------------------------------------------- #
def test_deux_voyageurs_se_disputent_la_derniere_place_via_la_plateforme(
        etat_neuf: None, plateforme: Client, gafsa: Client) -> None:
    """La Saga doit perdre proprement : un voyage confirmé, un échec net."""
    louage = _une_place_restante(gafsa)
    destination = louage["destination"]
    # On fige la concurrence sur ce louage précis en rendant les autres
    # indisponibles pour cette destination : la station reste seule juge.
    autres = [l for l in gafsa.get("/louages", parametres={
        "actifs_seulement": True, "destination": destination})
        if l["id"] != louage["id"]]
    for autre in autres:
        gafsa.post(f"/louages/{autre['id']}/indisponible", None,
                   parametres={"motif": "Mise à l'écart pour le test"})

    resultat = plateforme.post("/recherche", {
        "ville_depart": "Gafsa", "ville_arrivee": destination,
        "nb_places": 1, "rafraichir": True})
    itineraires = [i for i in resultat["itineraires"]
                   if i["reservable_integralement"]
                   and i["segments"][0]["louage_id"] == louage["id"]]
    if not itineraires:
        pytest.fail(f"La plateforme ne propose pas {louage['id']} : "
                    f"{resultat['diagnostic']['message']}")
    itineraire = itineraires[0]

    voyageurs = [plateforme.post("/inscription", {
        "identifiant": identifiant("course"),
        "nom_complet": f"Concurrent {indice}",
        "mot_de_passe": "mot-de-passe-de-test-2026"}) for indice in range(2)]

    def reserver(indice: int):
        concurrent = Client(ADRESSES.plateforme)
        try:
            return concurrent.brut("POST", "/reservations", corps={
                "itineraire": itineraire,
                "nom_passager": voyageurs[indice]["nom_complet"],
                "nb_places": 1, "confirmer": True},
                jeton=voyageurs[indice]["access_token"],
                entetes={"Idempotency-Key": identifiant("course")})
        finally:
            concurrent.fermer()

    reponses = _en_parallele(reserver, 2)
    gagnants = [r for r in reponses if r.status_code == 201]
    perdants = [r for r in reponses if r.status_code == 409]
    assert len(gagnants) == 1, [r.status_code for r in reponses]
    assert len(perdants) == 1, [r.status_code for r in reponses]

    gagnant = gagnants[0].json()
    assert gagnant["etat"] == "CONFIRME"
    perdant = perdants[0].json()
    assert perdant["etat"] in ("ECHEC", "ECHEC_COMPENSE"), perdant["etat"]
    assert perdant["echec"], "Le perdant doit savoir pourquoi il a perdu."
    assert perdant["compensation_etat"] in ("NON_REQUISE", "REUSSIE")

    etat = gafsa.get(f"/louages/{louage['id']}/disponibilite")
    assert etat["places_libres"] == 0
    assert etat["places_reservees"] == 1, (
        "La place a été vendue deux fois, ou pas du tout.")

    plateforme.delete(f"/voyages/{gagnant['id']}",
                      parametres={"motif": "Fin du test"},
                      jeton=voyageurs[reponses.index(gagnants[0])]
                      ["access_token"])
