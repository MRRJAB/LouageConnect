# -*- coding: utf-8 -*-
"""Service REST de la station de Sfax, appelé tel qu'il est publié.

Ce qui est vérifié : les verbes et les codes de statut, la représentation
des ressources, l'idempotence d'une création rejouée, les refus métier et
le fait qu'une station n'ouvre pas ses données d'exploitation à un appelant
non identifié.
"""
from __future__ import annotations

import httpx
import pytest

from tests_integration.outils import (ADRESSES, Client, code_erreur,
                                      identifiant, message_erreur)


# --------------------------------------------------------------------------- #
# Ressources et représentations
# --------------------------------------------------------------------------- #
def test_trajets_ne_publient_que_les_departs_de_sfax(sfax: Client) -> None:
    trajets = sfax.get("/trajets")
    assert trajets, "La station doit publier ses liaisons."
    assert {t["ville_depart"] for t in trajets} == {"Sfax"}
    for trajet in trajets:
        assert trajet["id"].startswith("sfax:"), (
            "Les identifiants publiés sont préfixés par la station.")
        assert trajet["tarif_dt"] > 0


def test_un_louage_expose_une_disponibilite_coherente(sfax: Client) -> None:
    louage = sfax.get("/louages", parametres={"actifs_seulement": True})[0]
    disponibilite = sfax.get(f"/louages/{louage['id']}/disponibilite")
    assert disponibilite["louage_id"] == louage["id"]
    total = (disponibilite["places_libres"] + disponibilite["places_bloquees"]
             + disponibilite["places_reservees"] + disponibilite["places_occupees"])
    assert total == disponibilite["places_capacite"]
    assert disponibilite["quota_en_ligne_restant"] <= disponibilite["places_capacite"]


def test_louage_inconnu_renvoie_404(sfax: Client) -> None:
    reponse = sfax.brut("GET", "/louages/sfax:999999")
    assert reponse.status_code == 404
    assert code_erreur(reponse) == "RESSOURCE_INTROUVABLE", reponse.text


def test_identifiant_mal_forme_est_refuse(sfax: Client) -> None:
    reponse = sfax.brut("GET", "/louages/pas-un-identifiant/disponibilite")
    assert reponse.status_code in (400, 404, 422), reponse.text


# --------------------------------------------------------------------------- #
# Authentification
# --------------------------------------------------------------------------- #
def test_les_donnees_d_exploitation_exigent_une_identite() -> None:
    """Sans clé ni jeton, la station ne livre pas ses véhicules."""
    anonyme = Client(ADRESSES.sfax)
    try:
        reponse = anonyme.brut("GET", "/vehicules", sans_authentification=True)
        assert reponse.status_code in (401, 403), reponse.text
    finally:
        anonyme.fermer()


def test_une_cle_de_service_suffit_a_un_partenaire(partenaire_sfax: Client) -> None:
    """La plateforme partenaire lit le catalogue avec sa seule clé de service."""
    assert partenaire_sfax.get("/trajets")
    assert partenaire_sfax.get("/louages", parametres={"actifs_seulement": True})


def test_une_cle_de_service_ne_vaut_pas_identite_d_agent(
        partenaire_sfax: Client, sfax: Client) -> None:
    """Séparation des rôles : un partenaire ne pilote pas la station."""
    louage = sfax.get("/louages", parametres={"actifs_seulement": True})[0]
    reponse = partenaire_sfax.brut(
        "POST", f"/louages/{louage['id']}/passagers",
        corps={"nom": "Intrus Partenaire", "nb_places": 1})
    assert reponse.status_code in (401, 403), reponse.text


def test_jeton_invalide_est_refuse() -> None:
    client = Client(ADRESSES.sfax)
    try:
        reponse = client.brut("GET", "/vehicules", jeton="jeton.bidon.invalide",
                              sans_authentification=True)
        assert reponse.status_code in (401, 403)
    finally:
        client.fermer()


def test_mauvais_mot_de_passe_ne_donne_pas_de_jeton() -> None:
    client = Client(ADRESSES.sfax)
    try:
        reponse = client.brut("POST", "/auth/token", corps={
            "identifiant": ADRESSES.agent_sfax, "mot_de_passe": "faux"})
        assert reponse.status_code == 401
        assert "faux" not in reponse.text
    finally:
        client.fermer()


# --------------------------------------------------------------------------- #
# Cycle de vie d'une réservation
# --------------------------------------------------------------------------- #
@pytest.fixture
def louage_sfax(sfax: Client) -> dict:
    louages = sfax.get("/louages", parametres={"actifs_seulement": True})
    libres = [l for l in louages if l["disponibilite"]["reservable"]
              and l["disponibilite"]["quota_en_ligne_restant"] >= 1]
    if not libres:
        pytest.fail("Aucun louage réservable à Sfax pour ce test.")
    return max(libres,
               key=lambda l: l["disponibilite"]["quota_en_ligne_restant"])


def test_creation_renvoie_201_et_une_ressource_localisable(
        partenaire_sfax: Client, louage_sfax: dict) -> None:
    reponse = partenaire_sfax.brut("POST", "/reservations", corps={
        "louage_id": louage_sfax["id"], "nom_passager": "Voyageur REST",
        "nb_places": 1, "source": "EN_LIGNE"})
    assert reponse.status_code == 201, reponse.text
    reservation = reponse.json()
    assert reservation["code"].startswith("SFX-")
    assert reservation["etat"] == "TEMPORAIRE"
    assert reservation["expire_le"], "Une place bloquée doit avoir une échéance."

    relecture = partenaire_sfax.get(f"/reservations/{reservation['code']}")
    assert relecture["code"] == reservation["code"]

    partenaire_sfax.delete(f"/reservations/{reservation['code']}",
                           parametres={"motif": "Test d'intégration"})


def test_confirmation_puis_annulation(partenaire_sfax: Client,
                                      louage_sfax: dict) -> None:
    reservation = partenaire_sfax.post("/reservations", {
        "louage_id": louage_sfax["id"], "nom_passager": "Voyageur Confirme",
        "nb_places": 1, "source": "EN_LIGNE"})
    code = reservation["code"]

    confirmee = partenaire_sfax.patch(f"/reservations/{code}",
                                      {"action": "CONFIRMER"})
    assert confirmee["etat"] == "CONFIRMEE"

    annulee = partenaire_sfax.delete(f"/reservations/{code}",
                                     parametres={"motif": "Fin de test"})
    assert annulee["etat"] == "ANNULEE"


def test_cle_d_idempotence_rejouee_ne_cree_pas_de_seconde_place(
        partenaire_sfax: Client, louage_sfax: dict) -> None:
    cle = identifiant("idem-rest")
    corps = {"louage_id": louage_sfax["id"], "nom_passager": "Voyageur Idem",
             "nb_places": 1, "source": "EN_LIGNE"}
    premiere = partenaire_sfax.brut("POST", "/reservations", corps=corps,
                                    entetes={"Idempotency-Key": cle})
    seconde = partenaire_sfax.brut("POST", "/reservations", corps=corps,
                                   entetes={"Idempotency-Key": cle})
    assert premiere.status_code == 201
    assert seconde.status_code in (200, 201)
    assert premiere.json()["code"] == seconde.json()["code"], (
        "Deux places ont été créées pour une seule demande.")

    partenaire_sfax.delete(f"/reservations/{premiere.json()['code']}",
                           parametres={"motif": "Fin de test"})


def test_annulation_rejouee_reste_acceptee(partenaire_sfax: Client,
                                           louage_sfax: dict) -> None:
    """La compensation de la Saga doit pouvoir être réémise."""
    reservation = partenaire_sfax.post("/reservations", {
        "louage_id": louage_sfax["id"], "nom_passager": "Voyageur Annule",
        "nb_places": 1, "source": "EN_LIGNE"})
    code = reservation["code"]
    premiere = partenaire_sfax.delete(f"/reservations/{code}",
                                      parametres={"motif": "Première"})
    seconde = partenaire_sfax.brut("DELETE", f"/reservations/{code}",
                                   parametres={"motif": "Seconde"})
    assert premiere["etat"] == "ANNULEE"
    assert seconde.status_code == 200, seconde.text
    assert seconde.json()["etat"] == "ANNULEE"


def test_reservation_inconnue_renvoie_404(partenaire_sfax: Client) -> None:
    reponse = partenaire_sfax.brut("GET", "/reservations/SFX-ZZZZZZ")
    assert reponse.status_code == 404
    assert "SFX-ZZZZZZ" in message_erreur(reponse)


def test_nombre_de_places_hors_bornes_est_refuse(partenaire_sfax: Client,
                                                 louage_sfax: dict) -> None:
    reponse = partenaire_sfax.brut("POST", "/reservations", corps={
        "louage_id": louage_sfax["id"], "nom_passager": "Trop de places",
        "nb_places": 99, "source": "EN_LIGNE"})
    assert reponse.status_code == 422, reponse.text


def test_champ_obligatoire_absent_est_refuse(partenaire_sfax: Client) -> None:
    reponse = partenaire_sfax.brut("POST", "/reservations",
                                   corps={"nb_places": 1})
    assert reponse.status_code == 422


def test_action_inconnue_sur_une_reservation_est_refusee(
        partenaire_sfax: Client, louage_sfax: dict) -> None:
    reservation = partenaire_sfax.post("/reservations", {
        "louage_id": louage_sfax["id"], "nom_passager": "Voyageur Action",
        "nb_places": 1, "source": "EN_LIGNE"})
    reponse = partenaire_sfax.brut("PATCH", f"/reservations/{reservation['code']}",
                                   corps={"action": "TELEPORTER"})
    assert reponse.status_code in (400, 422), reponse.text
    partenaire_sfax.delete(f"/reservations/{reservation['code']}",
                           parametres={"motif": "Fin de test"})


# --------------------------------------------------------------------------- #
# Santé et administration
# --------------------------------------------------------------------------- #
def test_sante_decrit_la_station_sans_divulguer_de_secret(sfax: Client) -> None:
    sante = sfax.get("/sante")
    assert sante["statut"] == "OK"
    assert sante["station_id"] == "sfax"
    texte = httpx.get(f"{ADRESSES.sfax}/sante", timeout=5.0).text
    assert ADRESSES.cle_admin_sfax not in texte
    assert ADRESSES.cle_service_sfax not in texte


def test_l_administration_exige_sa_propre_cle(sfax: Client) -> None:
    """Le jeton d'agent ne vaut pas clé d'administration."""
    reponse = sfax.brut("POST", "/admin/reinitialiser",
                        parametres={"confirmation": "REINITIALISER-SFAX"})
    assert reponse.status_code in (401, 403), reponse.text


def test_la_reinitialisation_exige_la_confirmation_exacte(sfax: Client) -> None:
    reponse = sfax.brut("POST", "/admin/reinitialiser",
                        parametres={"confirmation": "oui"},
                        cle_api=ADRESSES.cle_admin_sfax)
    assert reponse.status_code in (400, 422), reponse.text
