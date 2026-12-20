# -*- coding: utf-8 -*-
"""Événements des stations et temps réel.

Deux mécanismes différents, éprouvés ici dans leurs cas difficiles :

* le webhook station → plateforme, livré « au moins une fois » : un même
  événement envoyé deux fois ne doit produire qu'un seul effet ;
* le WebSocket plateforme → navigateur : une coupure ne doit rien faire
  perdre, puisque la notification est persistée avant d'être diffusée.

Le second mécanisme est éprouvé en coupant réellement la connexion, puis en
rattrapant par ``/notifications/manquees``.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
import websockets

from tests_integration.outils import ADRESSES, Client, attendre, identifiant


def enveloppe_evenement(type_evenement: str = "PLACE_CONFIRMEE",
                        **donnees: Any) -> dict[str, Any]:
    return {
        "type": type_evenement,
        "station_id": "sfax",
        "protocole": "REST",
        "donnees": {"code": "SFX-TEST01", "louage_id": "sfax:1",
                    "ville_depart": "Sfax", "ville_arrivee": "Tunis",
                    **donnees},
    }


# --------------------------------------------------------------------------- #
# Webhooks : authentification et dédoublonnage
# --------------------------------------------------------------------------- #
def test_un_webhook_sans_cle_est_refuse(plateforme: Client) -> None:
    reponse = plateforme.brut("POST", "/webhooks/stations",
                              corps=enveloppe_evenement(),
                              entetes={"X-Event-Id": identifiant("evt")},
                              sans_authentification=True)
    assert reponse.status_code == 401, reponse.text


def test_un_webhook_avec_une_mauvaise_cle_est_refuse(plateforme: Client) -> None:
    reponse = plateforme.brut("POST", "/webhooks/stations",
                              corps=enveloppe_evenement(),
                              cle_api="mauvaise-cle-webhook",
                              entetes={"X-Event-Id": identifiant("evt")},
                              sans_authentification=True)
    assert reponse.status_code in (401, 403), reponse.text


def test_un_evenement_livre_deux_fois_n_est_compte_qu_une_fois(
        plateforme: Client) -> None:
    """Livraison « au moins une fois » : le récepteur dédoublonne.

    La station réémet tant qu'elle n'a pas d'accusé. La plateforme doit
    répondre 200 au doublon — un 4xx ferait réessayer la station
    indéfiniment — tout en ne l'enregistrant qu'une seule fois.
    """
    event_id = identifiant("evt-double")
    enveloppe = enveloppe_evenement(code="SFX-DOUBLE")
    avant = plateforme.get("/supervision/evenements/statistiques")

    premiere = plateforme.brut(
        "POST", "/webhooks/stations", corps=enveloppe,
        cle_api=ADRESSES.cle_webhook,
        entetes={"X-Event-Id": event_id, "X-Station-Id": "sfax"},
        sans_authentification=True)
    seconde = plateforme.brut(
        "POST", "/webhooks/stations", corps=enveloppe,
        cle_api=ADRESSES.cle_webhook,
        entetes={"X-Event-Id": event_id, "X-Station-Id": "sfax"},
        sans_authentification=True)

    assert premiere.status_code == 200, premiere.text
    assert seconde.status_code == 200, (
        "Un doublon doit être acquitté, sinon la station réessaie sans fin.")
    assert premiere.json()["doublon"] is False
    assert seconde.json()["doublon"] is True

    apres = plateforme.get("/supervision/evenements/statistiques")
    assert apres["evenements_recus"] == avant["evenements_recus"] + 1, (
        "Le doublon a été enregistré comme un nouvel événement.")
    assert (apres["livraisons_dupliquees_ignorees"]
            == avant["livraisons_dupliquees_ignorees"] + 1)


def test_un_evenement_sans_station_emettrice_est_refuse(
        plateforme: Client) -> None:
    """La clé de webhook ne dit pas qui émet : la station doit se nommer."""
    reponse = plateforme.brut(
        "POST", "/webhooks/stations", corps=enveloppe_evenement(),
        cle_api=ADRESSES.cle_webhook,
        entetes={"X-Event-Id": identifiant("evt-sans-station")},
        sans_authentification=True)
    assert reponse.status_code == 403, reponse.text
    assert "X-Station-Id" in reponse.text


def test_un_evenement_sans_identifiant_est_refuse(plateforme: Client) -> None:
    """Sans identifiant, le dédoublonnage serait impossible."""
    reponse = plateforme.brut(
        "POST", "/webhooks/stations", corps=enveloppe_evenement(),
        cle_api=ADRESSES.cle_webhook,
        entetes={"X-Station-Id": "sfax"}, sans_authentification=True)
    assert reponse.status_code in (400, 422), reponse.text


def test_un_corps_illisible_est_refuse_proprement(plateforme: Client) -> None:
    reponse = plateforme.http.post(
        f"{ADRESSES.plateforme}/webhooks/stations",
        content=b"{ceci n'est pas du JSON",
        headers={"X-API-Key": ADRESSES.cle_webhook,
                 "X-Station-Id": "sfax",
                 "X-Event-Id": identifiant("evt-illisible"),
                 "Content-Type": "application/json"})
    assert reponse.status_code == 400, reponse.text
    assert "erreur" in reponse.json()


# --------------------------------------------------------------------------- #
# Les stations émettent réellement
# --------------------------------------------------------------------------- #
def test_une_action_en_station_fait_remonter_un_evenement(
        plateforme: Client, sfax: Client) -> None:
    """La file d'attente de la station se vide d'elle-même vers la plateforme."""
    avant = plateforme.get(
        "/supervision/evenements/statistiques")["evenements_recus"]
    attente_avant = sfax.get("/evenements")["en_attente"]
    louage = max(sfax.get("/louages", parametres={"actifs_seulement": True}),
                 key=lambda l: l["disponibilite"]["quota_en_ligne_restant"])
    reservation = sfax.post("/reservations", {
        "louage_id": louage["id"], "nom_passager": "Voyageur Événement",
        "nb_places": 1, "source": "EN_LIGNE"})
    sfax.patch(f"/reservations/{reservation['code']}", {"action": "CONFIRMER"})
    try:
        attendre(
            lambda: plateforme.get("/supervision/evenements/statistiques")
            ["evenements_recus"] > avant,
            delai_s=20.0,
            message="aucun événement reçu après une confirmation en station")
        # La file sortante se vide d'elle-même : les deux faits métier qui
        # viennent d'avoir lieu sont partis, et la file n'a pas grossi. On
        # ne l'exige pas vide : une livraison antérieure peut rester en
        # attente sans que cette station soit en cause.
        journal = attendre(
            lambda: (sfax.get("/evenements")
                     if sfax.get("/evenements")["en_attente"] <= attente_avant
                     else None),
            delai_s=20.0,
            message="la file sortante de la station ne se vide pas")
        assert journal["en_attente"] <= attente_avant, journal
    finally:
        sfax.delete(f"/reservations/{reservation['code']}",
                    parametres={"motif": "Fin du test"})


# --------------------------------------------------------------------------- #
# WebSocket
# --------------------------------------------------------------------------- #
def adresse_ws(canal: str) -> str:
    return ADRESSES.plateforme.replace("http://", "ws://") + f"/ws/{canal}"


def test_le_canal_technique_accueille_et_repond_au_ping() -> None:
    async def scenario() -> tuple[dict, dict]:
        async with websockets.connect(adresse_ws("technique"),
                                      open_timeout=10) as connexion:
            bienvenue = json.loads(await asyncio.wait_for(connexion.recv(), 10))
            await connexion.send("ping")
            pong = json.loads(await asyncio.wait_for(connexion.recv(), 10))
            return bienvenue, pong

    bienvenue, pong = asyncio.run(scenario())
    assert bienvenue["type"] == "BIENVENUE"
    assert bienvenue["donnees"]["rattrapage"].startswith("/notifications/manquees")
    assert pong["type"] == "PONG"


def test_un_appel_de_service_est_diffuse_en_direct(plateforme: Client) -> None:
    """Le tableau de bord technique voit passer les appels SOAP et REST."""
    async def scenario() -> list[dict]:
        async with websockets.connect(adresse_ws("technique"),
                                      open_timeout=10) as connexion:
            await asyncio.wait_for(connexion.recv(), 10)      # BIENVENUE
            await asyncio.to_thread(plateforme.post, "/recherche", {
                "ville_depart": "Gafsa", "ville_arrivee": "Sfax",
                "nb_places": 1, "rafraichir": True})
            messages = []
            try:
                while len(messages) < 2:
                    brut = await asyncio.wait_for(connexion.recv(), 10)
                    messages.append(json.loads(brut))
            except asyncio.TimeoutError:
                pass
            return messages

    messages = asyncio.run(scenario())
    assert messages, "Aucun message diffusé pendant une recherche."
    types = {m["type"] for m in messages}
    assert "APPEL_SERVICE_WEB" in types, types
    appel = next(m for m in messages if m["type"] == "APPEL_SERVICE_WEB")
    assert appel["donnees"]["protocole"] in ("SOAP", "REST"), appel


@pytest.mark.lent
def test_une_coupure_du_canal_ne_fait_rien_perdre(
        etat_neuf: None, plateforme: Client, voyageur: dict) -> None:
    """Le scénario de la reconnexion : rien ne doit manquer.

    Le client note le dernier identifiant reçu, se déconnecte, laisse passer
    des événements, puis se reconnecte et rattrape par l'API. C'est ce qui
    permet à la plateforme de ne garder aucun état par client.
    """
    async def ouvrir_et_noter() -> int:
        async with websockets.connect(adresse_ws("voyageur"),
                                      open_timeout=10) as connexion:
            bienvenue = json.loads(await asyncio.wait_for(connexion.recv(), 10))
            return int(bienvenue["donnees"]["dernier_id_notification"])

    dernier_id = asyncio.run(ouvrir_et_noter())   # puis la connexion est coupée

    # Pendant la coupure, un voyage est réservé : des notifications naissent.
    resultat = plateforme.post("/recherche", {
        "ville_depart": "Gafsa", "ville_arrivee": "Sfax", "nb_places": 1})
    reservables = [i for i in resultat["itineraires"]
                   if i["reservable_integralement"]]
    assert reservables, resultat["diagnostic"]["message"]
    workflow = plateforme.post("/reservations", {
        "itineraire": reservables[0], "nom_passager": voyageur["nom_complet"],
        "nb_places": 1, "confirmer": True},
        jeton=voyageur["access_token"],
        entetes={"Idempotency-Key": identifiant("coupure")})

    # Reconnexion : le client rattrape ce qu'il a manqué.
    rattrapage = attendre(
        lambda: (plateforme.get("/notifications/manquees",
                                parametres={"dernier_id": dernier_id},
                                jeton=voyageur["access_token"])
                 or {}).get("nb_manquees"),
        delai_s=15.0, message="aucune notification rattrapée après la coupure")
    assert rattrapage >= 1

    manquees = plateforme.get("/notifications/manquees",
                              parametres={"dernier_id": dernier_id},
                              jeton=voyageur["access_token"])
    identifiants = [n["id"] for n in manquees["notifications"]]
    assert identifiants == sorted(identifiants), "Le rattrapage doit être ordonné."
    assert all(i > dernier_id for i in identifiants), (
        "Le rattrapage renvoie des notifications déjà reçues.")
    assert manquees["dernier_id"] >= max(identifiants)

    # Rien n'est perdu : les mêmes notifications sont aussi dans la liste
    # normale du voyageur.
    liste = plateforme.get("/notifications", jeton=voyageur["access_token"])
    connus = {n["id"] for n in liste["notifications"]}
    assert set(identifiants) <= connus

    plateforme.delete(f"/voyages/{workflow['id']}",
                      parametres={"motif": "Fin du test"},
                      jeton=voyageur["access_token"])


def test_le_rattrapage_exige_une_identite(plateforme: Client) -> None:
    reponse = plateforme.brut("GET", "/notifications/manquees",
                              parametres={"dernier_id": 0},
                              sans_authentification=True)
    assert reponse.status_code == 401
