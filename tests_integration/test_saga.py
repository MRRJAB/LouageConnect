# -*- coding: utf-8 -*-
"""Orchestration Saga : réservation, confirmation, compensation.

Deux stations autonomes ne partagent pas de transaction. La plateforme
obtient donc les places l'une après l'autre et, si une étape échoue, rend
celles déjà obtenues par des transactions compensatoires. Ces tests
vérifient le résultat **chez les stations**, pas seulement l'état interne
de la plateforme : une compensation qui ne libère pas la place est une
compensation ratée.
"""
from __future__ import annotations

import copy
from typing import Any

import pytest

from tests_integration.outils import Client, attendre, identifiant


# --------------------------------------------------------------------------- #
# Aides
# --------------------------------------------------------------------------- #
def chercher(plateforme: Client, depart: str, arrivee: str,
             places: int = 1) -> dict[str, Any]:
    resultat = plateforme.post("/recherche", {
        "ville_depart": depart, "ville_arrivee": arrivee,
        "nb_places": places, "inclure_non_garantis": True})
    reservables = [i for i in resultat["itineraires"]
                   if i["reservable_integralement"]]
    if not reservables:
        pytest.skip(f"Aucun itinéraire réservable {depart} → {arrivee} : "
                    f"{resultat['diagnostic']['message']}")
    return reservables[0]


def reserver(plateforme: Client, voyageur: dict, itineraire: dict,
             *, confirmer: bool = False, cle: str | None = None,
             nb_places: int = 1) -> dict[str, Any]:
    return plateforme.post("/reservations", {
        "itineraire": itineraire, "nom_passager": voyageur["nom_complet"],
        "nb_places": nb_places, "confirmer": confirmer},
        jeton=voyageur["access_token"],
        entetes={"Idempotency-Key": cle or identifiant("idem")})


def etat_reservation(gafsa: Client, sfax: Client, reservation: dict) -> str:
    """État de la place tel que **la station** le déclare."""
    client = gafsa if reservation["station_id"] == "gafsa" else sfax
    return client.get(f"/reservations/{reservation['code']}")["etat"]


def places_libres(gafsa: Client, sfax: Client, louage_id: str) -> int:
    client = gafsa if louage_id.startswith("gafsa") else sfax
    return client.get(f"/louages/{louage_id}/disponibilite")["places_libres"]


# --------------------------------------------------------------------------- #
# Chemin nominal
# --------------------------------------------------------------------------- #
def test_reservation_directe_bloque_puis_confirme(plateforme: Client,
                                                  gafsa: Client, sfax: Client,
                                                  voyageur: dict) -> None:
    itineraire = chercher(plateforme, "Gafsa", "Sfax")
    workflow = reserver(plateforme, voyageur, itineraire)

    assert workflow["etat"] == "PLACES_BLOQUEES", workflow["etat"]
    assert workflow["compensation_etat"] == "NON_REQUISE"
    reservations = workflow["resultat"]["reservations"]
    assert len(reservations) == 1
    assert etat_reservation(gafsa, sfax, reservations[0]) == "TEMPORAIRE"

    confirme = plateforme.post(f"/voyages/{workflow['id']}/confirmer", None,
                               jeton=voyageur["access_token"])
    assert confirme["etat"] == "CONFIRME"
    assert etat_reservation(gafsa, sfax, reservations[0]) == "CONFIRMEE"

    # Nettoyage : la place est rendue à la station.
    plateforme.delete(f"/voyages/{workflow['id']}",
                      parametres={"motif": "Fin du test d'intégration"},
                      jeton=voyageur["access_token"])


def test_reservation_en_un_appel_avec_confirmation(plateforme: Client,
                                                   gafsa: Client, sfax: Client,
                                                   voyageur: dict) -> None:
    itineraire = chercher(plateforme, "Gafsa", "Sfax")
    workflow = reserver(plateforme, voyageur, itineraire, confirmer=True)
    assert workflow["etat"] == "CONFIRME"
    assert workflow["reussi"] is True
    for reservation in workflow["resultat"]["reservations"]:
        assert etat_reservation(gafsa, sfax, reservation) == "CONFIRMEE"
    plateforme.delete(f"/voyages/{workflow['id']}",
                      parametres={"motif": "Fin du test"},
                      jeton=voyageur["access_token"])


def test_voyage_avec_correspondance_engage_les_deux_stations(
        etat_neuf: None, plateforme: Client, gafsa: Client, sfax: Client,
        voyageur: dict) -> None:
    """Le cœur du projet : une place dans chaque station, coordonnées."""
    itineraire = chercher(plateforme, "Gafsa", "Gabès")
    workflow = reserver(plateforme, voyageur, itineraire, confirmer=True)

    assert workflow["etat"] == "CONFIRME", workflow.get("echec")
    reservations = workflow["resultat"]["reservations"]
    assert len(reservations) == 2, reservations
    assert {r["station_id"] for r in reservations} == {"gafsa", "sfax"}
    assert {r["protocole"] for r in reservations} == {"SOAP", "REST"}
    for reservation in reservations:
        assert etat_reservation(gafsa, sfax, reservation) == "CONFIRMEE"

    # Chaque étape porte sa compensation prévue et sa clé d'idempotence.
    detail = plateforme.get(f"/supervision/workflows/{workflow['id']}")
    assert len(detail["etapes"]) == 4, detail["etapes"]
    for etape in detail["etapes"]:
        assert etape["cle_idempotence"], etape
        assert etape["etat"] == "REUSSIE", etape

    plateforme.delete(f"/voyages/{workflow['id']}",
                      parametres={"motif": "Fin du test"},
                      jeton=voyageur["access_token"])


# --------------------------------------------------------------------------- #
# Idempotence
# --------------------------------------------------------------------------- #
def test_la_meme_cle_ne_reserve_pas_deux_fois(plateforme: Client,
                                              voyageur: dict) -> None:
    """Un double clic ne doit pas produire deux voyages ni deux places."""
    itineraire = chercher(plateforme, "Gafsa", "Sfax")
    cle = identifiant("double-clic")
    premier = reserver(plateforme, voyageur, itineraire, cle=cle)
    second = plateforme.brut("POST", "/reservations", corps={
        "itineraire": itineraire, "nom_passager": voyageur["nom_complet"],
        "nb_places": 1, "confirmer": False},
        jeton=voyageur["access_token"], entetes={"Idempotency-Key": cle})

    assert second.status_code == 200, (
        "Une demande rejouée se signale par 200, pas par une création 201.")
    assert second.json()["id"] == premier["id"]
    codes_premier = {r["code"] for r in premier["resultat"]["reservations"]}
    codes_second = {r["code"] for r in second.json()["resultat"]["reservations"]}
    assert codes_premier == codes_second

    plateforme.delete(f"/voyages/{premier['id']}",
                      parametres={"motif": "Fin du test"},
                      jeton=voyageur["access_token"])


def test_les_etapes_portent_des_cles_d_idempotence_stables(
        plateforme: Client, voyageur: dict) -> None:
    """La clé d'une étape dérive du voyage : une reprise ne duplique rien."""
    itineraire = chercher(plateforme, "Gafsa", "Sfax")
    workflow = reserver(plateforme, voyageur, itineraire)
    detail = plateforme.get(f"/supervision/workflows/{workflow['id']}")
    cles = [e["cle_idempotence"] for e in detail["etapes"]]
    assert len(set(cles)) == len(cles), f"Clés dupliquées : {cles}"
    for cle in cles:
        assert cle.startswith(workflow["id"]), cle
    plateforme.delete(f"/voyages/{workflow['id']}",
                      parametres={"motif": "Fin du test"},
                      jeton=voyageur["access_token"])


# --------------------------------------------------------------------------- #
# Annulation par le voyageur : compensation complète
# --------------------------------------------------------------------------- #
def test_annulation_rend_toutes_les_places(etat_neuf: None,
                                           plateforme: Client, gafsa: Client,
                                           sfax: Client, voyageur: dict) -> None:
    itineraire = chercher(plateforme, "Gafsa", "Gabès")
    workflow = reserver(plateforme, voyageur, itineraire, confirmer=True)
    reservations = workflow["resultat"]["reservations"]
    libres_avant = {r["louage_id"]: places_libres(gafsa, sfax, r["louage_id"])
                    for r in reservations}

    annule = plateforme.delete(f"/voyages/{workflow['id']}",
                               parametres={"motif": "Changement de programme"},
                               jeton=voyageur["access_token"])
    assert annule["etat"] == "ANNULE"
    assert annule["compensation_etat"] == "REUSSIE"

    for reservation in reservations:
        assert etat_reservation(gafsa, sfax, reservation) == "ANNULEE", (
            f"La place {reservation['code']} n'a pas été rendue à "
            f"{reservation['station_id']}.")
        apres = places_libres(gafsa, sfax, reservation["louage_id"])
        assert apres == libres_avant[reservation["louage_id"]] + 1, (
            "La place annulée n'est pas revenue dans le stock de la station.")


def test_annulation_rejouee_reste_sans_effet(plateforme: Client,
                                             voyageur: dict) -> None:
    itineraire = chercher(plateforme, "Gafsa", "Sfax")
    workflow = reserver(plateforme, voyageur, itineraire)
    premiere = plateforme.delete(f"/voyages/{workflow['id']}",
                                 parametres={"motif": "Première annulation"},
                                 jeton=voyageur["access_token"])
    seconde = plateforme.brut("DELETE", f"/voyages/{workflow['id']}",
                              parametres={"motif": "Seconde annulation"},
                              jeton=voyageur["access_token"])
    assert premiere["etat"] == "ANNULE"
    assert seconde.status_code in (200, 409), seconde.text
    if seconde.status_code == 200:
        assert seconde.json()["etat"] == "ANNULE"


# --------------------------------------------------------------------------- #
# Échec du second segment : compensation du premier
# --------------------------------------------------------------------------- #
def test_echec_du_second_segment_compense_le_premier(
        etat_neuf: None, plateforme: Client, gafsa: Client, sfax: Client,
        voyageur: dict) -> None:
    """Scénario central de la Saga.

    L'itinéraire soumis est réel, mais son second segment désigne un louage
    que la station de correspondance ne connaît pas. La première place est
    donc obtenue, la seconde refusée, et la plateforme doit rendre la
    première — sans transaction distribuée, par une annulation explicite.
    """
    itineraire = copy.deepcopy(chercher(plateforme, "Gafsa", "Gabès"))
    premier_louage = itineraire["segments"][0]["louage_id"]
    libres_avant = places_libres(gafsa, sfax, premier_louage)
    itineraire["segments"][1]["louage_id"] = "sfax:999999"

    reponse = plateforme.brut("POST", "/reservations", corps={
        "itineraire": itineraire, "nom_passager": voyageur["nom_complet"],
        "nb_places": 1, "confirmer": True},
        jeton=voyageur["access_token"],
        entetes={"Idempotency-Key": identifiant("echec-second")})

    assert reponse.status_code == 409, reponse.text
    workflow = reponse.json().get("erreur", {}).get("details", {}).get("voyage") \
        or reponse.json()
    identifiant_voyage = workflow.get("id") or workflow.get("workflow_id")
    assert identifiant_voyage, reponse.text

    detail = plateforme.get(f"/supervision/workflows/{identifiant_voyage}")
    assert detail["etat"] == "ECHEC_COMPENSE", detail["etat"]
    assert detail["compensation_etat"] == "REUSSIE"
    assert detail["echec"], "Un échec doit être décrit, pas seulement constaté."

    # La compensation s'inscrit sur l'étape qu'elle défait : l'étape
    # « RESERVER » du premier segment passe à COMPENSEE et garde la trace
    # de l'annulation envoyée à la station.
    compensees = [e for e in detail["etapes"] if e["etat"] == "COMPENSEE"]
    assert compensees, (
        f"Aucune étape compensée : {[(e['action'], e['etat']) for e in detail['etapes']]}")
    for etape in compensees:
        assert etape["action"] == "RESERVER"
        assert etape["compensation"] == "ANNULER"
        assert etape["reponse"].get("compensation"), (
            "La trace de l'annulation envoyée à la station est absente.")

    # Vérification chez la station : la place du premier segment est rendue.
    codes = [e["reponse"].get("code") for e in compensees
             if isinstance(e.get("reponse"), dict)]
    for code in filter(None, codes):
        client = gafsa if code.startswith("GFS") else sfax
        assert client.get(f"/reservations/{code}")["etat"] == "ANNULEE"
    attendre(
        lambda: places_libres(gafsa, sfax, premier_louage) == libres_avant,
        message="la place du premier segment n'a pas été rendue à la station")


def test_un_itineraire_avec_un_louage_inconnu_ne_laisse_aucune_trace(
        plateforme: Client, gafsa: Client, sfax: Client,
        voyageur: dict) -> None:
    """Échec dès le premier segment : rien à compenser, et rien d'écrit."""
    itineraire = copy.deepcopy(chercher(plateforme, "Gafsa", "Sfax"))
    itineraire["segments"][0]["louage_id"] = "gafsa:999999"
    reponse = plateforme.brut("POST", "/reservations", corps={
        "itineraire": itineraire, "nom_passager": voyageur["nom_complet"],
        "nb_places": 1, "confirmer": True},
        jeton=voyageur["access_token"],
        entetes={"Idempotency-Key": identifiant("echec-premier")})
    assert reponse.status_code in (404, 409), reponse.text


# --------------------------------------------------------------------------- #
# Propriété du voyage
# --------------------------------------------------------------------------- #
def test_un_voyage_n_est_visible_que_par_son_voyageur(
        plateforme: Client, voyageur: dict) -> None:
    itineraire = chercher(plateforme, "Gafsa", "Sfax")
    workflow = reserver(plateforme, voyageur, itineraire)
    autre = plateforme.post("/inscription", {
        "identifiant": identifiant("intrus"), "nom_complet": "Autre Voyageur",
        "mot_de_passe": "mot-de-passe-de-test-2026"})

    lecture = plateforme.brut("GET", f"/voyages/{workflow['id']}",
                              jeton=autre["access_token"])
    assert lecture.status_code == 404, (
        "Un voyage ne doit pas être lisible par un autre voyageur.")
    annulation = plateforme.brut("DELETE", f"/voyages/{workflow['id']}",
                                 parametres={"motif": "Tentative"},
                                 jeton=autre["access_token"])
    assert annulation.status_code == 404

    plateforme.delete(f"/voyages/{workflow['id']}",
                      parametres={"motif": "Fin du test"},
                      jeton=voyageur["access_token"])


def test_reserver_exige_une_identite(plateforme: Client) -> None:
    itineraire = chercher(plateforme, "Gafsa", "Sfax")
    reponse = plateforme.brut("POST", "/reservations", corps={
        "itineraire": itineraire, "nom_passager": "Anonyme", "nb_places": 1},
        sans_authentification=True)
    assert reponse.status_code == 401


# --------------------------------------------------------------------------- #
# Vue d'ensemble
# --------------------------------------------------------------------------- #
def test_la_supervision_resume_l_orchestration(plateforme: Client,
                                               voyageur: dict) -> None:
    itineraire = chercher(plateforme, "Gafsa", "Sfax")
    workflow = reserver(plateforme, voyageur, itineraire, confirmer=True)
    resume = plateforme.get("/supervision/saga")
    assert resume["workflows"] >= 1
    assert "CONFIRME" in resume["par_etat"]
    actions = {e["action"] for e in resume["etapes"]}
    assert {"RESERVER", "CONFIRMER"} <= actions, actions
    plateforme.delete(f"/voyages/{workflow['id']}",
                      parametres={"motif": "Fin du test"},
                      jeton=voyageur["access_token"])
