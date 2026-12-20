# -*- coding: utf-8 -*-
"""Tests du contrat REST : méthodes HTTP, codes de statut, JSON, erreurs, sécurité."""
from __future__ import annotations

from tests.conftest import CLE_ADMIN, CLE_SERVICE


def test_openapi_est_genere(client):
    reponse = client.get("/openapi.json")
    assert reponse.status_code == 200
    schema = reponse.json()
    assert schema["openapi"].startswith("3.")
    chemins = schema["paths"]
    for attendu in (
        "/trajets", "/louages", "/louages/{louage_id}",
        "/louages/{louage_id}/disponibilite", "/tarifs", "/departs", "/historique",
        "/files-attente", "/reservations", "/reservations/{code}",
        "/reservations/{code}/check-in", "/louages/{louage_id}/passagers",
        "/louages/{louage_id}/depart",
    ):
        assert attendu in chemins, f"Endpoint manquant dans l'OpenAPI : {attendu}"
    assert "delete" in chemins["/reservations/{code}"]
    assert "patch" in chemins["/reservations/{code}"]


def test_sante_publique(client):
    reponse = client.get("/sante")
    assert reponse.status_code == 200
    corps = reponse.json()
    assert corps["statut"] == "OK"
    assert corps["station_id"] == "sfax"
    assert corps["protocole"] == "REST"


def test_lecture_sans_authentification_refusee(client):
    reponse = client.get("/trajets")
    assert reponse.status_code == 401
    assert reponse.json()["erreur"]["code"] == "NON_AUTHENTIFIE"


def test_cle_de_service_invalide_refusee(client):
    reponse = client.get("/trajets", headers={"X-API-Key": "mauvaise-cle"})
    assert reponse.status_code == 401


def test_operations_agent_interdites_avec_cle_de_service(client, louage_libre):
    """Une clé de service partenaire ne permet pas d'exploiter la station."""
    reponse = client.post(
        f"/louages/{louage_libre['id']}/passagers",
        json={"nom": "Test Interdit", "nb_places": 1},
        headers=CLE_SERVICE,
    )
    assert reponse.status_code == 401


def test_jeton_agent_invalide(client):
    reponse = client.get("/chauffeurs", headers={"Authorization": "Bearer faux.jeton.xyz"})
    assert reponse.status_code == 401


def test_authentification_agent_mauvais_mot_de_passe(client):
    reponse = client.post(
        "/auth/token", json={"identifiant": "agent.sfax", "mot_de_passe": "incorrect"}
    )
    assert reponse.status_code == 401


def test_trajets_structure_json(client):
    reponse = client.get("/trajets", headers=CLE_SERVICE)
    assert reponse.status_code == 200
    assert reponse.headers["content-type"].startswith("application/json")
    trajets = reponse.json()
    assert trajets, "La station doit desservir au moins une destination."
    for trajet in trajets:
        assert trajet["ville_depart"] == "Sfax"
        assert trajet["tarif_dt"] > 0
        assert trajet["duree_minutes"] > 0
    assert any(t["ville_arrivee"] == "Gabès" for t in trajets), "Accents UTF-8 préservés"


def test_methode_non_autorisee(client):
    reponse = client.put("/trajets", headers=CLE_SERVICE)
    assert reponse.status_code == 405


def test_ressource_introuvable(client):
    reponse = client.get("/louages/sfax:99999", headers=CLE_SERVICE)
    assert reponse.status_code == 404
    assert reponse.json()["erreur"]["code"] == "RESSOURCE_INTROUVABLE"


def test_identifiant_autre_station_refuse(client):
    reponse = client.get("/louages/gafsa:1", headers=CLE_SERVICE)
    assert reponse.status_code == 404
    assert "gafsa" in reponse.json()["erreur"]["message"]


def test_validation_corps_invalide(client, louage_libre):
    reponse = client.post(
        "/reservations",
        json={"louage_id": louage_libre["id"], "nom_passager": "A", "nb_places": 99},
        headers=CLE_SERVICE,
    )
    assert reponse.status_code == 422
    assert reponse.json()["erreur"]["code"] == "VALIDATION_ECHOUEE"


def test_champ_inconnu_refuse(client, louage_libre):
    reponse = client.post(
        "/reservations",
        json={
            "louage_id": louage_libre["id"], "nom_passager": "Test Extra",
            "champ_inconnu": "x",
        },
        headers=CLE_SERVICE,
    )
    assert reponse.status_code == 422


def test_administration_protegee(client):
    reponse = client.post("/admin/expirations")
    assert reponse.status_code == 403
    reponse = client.post("/admin/expirations", headers=CLE_ADMIN)
    assert reponse.status_code == 200


def test_reinitialisation_exige_confirmation(client):
    reponse = client.post(
        "/admin/reinitialiser", params={"confirmation": "oui"}, headers=CLE_ADMIN
    )
    assert reponse.status_code == 400
    assert reponse.json()["erreur"]["code"] == "REQUETE_INVALIDE"


def test_contrat_de_service(client):
    reponse = client.get("/contrat")
    assert reponse.status_code == 200
    corps = reponse.json()
    assert corps["protocole"] == "REST"
    assert corps["description_openapi"] == "/openapi.json"
