# -*- coding: utf-8 -*-
"""Tests métier de la station de Sfax : places, états, réservations, départs."""
from __future__ import annotations

import time

import pytest

from tests.conftest import CLE_ADMIN, CLE_SERVICE


def _disponibilite(client, louage_id: str) -> dict:
    reponse = client.get(f"/louages/{louage_id}/disponibilite", headers=CLE_SERVICE)
    assert reponse.status_code == 200
    return reponse.json()


def _creer_reservation(client, louage_id: str, nom: str, nb_places: int = 1, **extra):
    corps = {"louage_id": louage_id, "nom_passager": nom, "nb_places": nb_places}
    corps.update(extra)
    return client.post("/reservations", json=corps, headers=CLE_SERVICE)


# --------------------------------------------------------------------------- #
# Invariant de capacité
# --------------------------------------------------------------------------- #
def test_invariant_de_capacite(client):
    reponse = client.get("/louages", headers=CLE_SERVICE)
    for louage in reponse.json():
        d = louage["disponibilite"]
        total = (
            d["places_libres"] + d["places_bloquees"]
            + d["places_reservees"] + d["places_occupees"]
        )
        assert total == d["places_capacite"], f"Invariant rompu sur {louage['id']}"
        assert d["places_libres"] >= 0


def test_file_attente_un_seul_louage_en_remplissage(client):
    reponse = client.get("/files-attente", headers=CLE_SERVICE)
    for file_attente in reponse.json():
        en_remplissage = [
            l for l in file_attente["louages"]
            if l["etat"] in ("EN_REMPLISSAGE", "PRESQUE_COMPLET", "COMPLET", "PRET_A_PARTIR")
        ]
        assert len(en_remplissage) <= 1, (
            f"Plusieurs louages en remplissage pour {file_attente['destination']}"
        )
        positions = [l["position_file"] for l in file_attente["louages"]]
        assert positions == sorted(positions), "La file doit être ordonnée."


def test_louage_en_attente_non_reservable(client):
    reponse = client.get("/louages", params={"etat": "EN_ATTENTE"}, headers=CLE_SERVICE)
    louages = reponse.json()
    assert louages, "Les données initiales doivent contenir des louages en attente."
    cible = louages[0]
    assert cible["disponibilite"]["reservable"] is False
    echec = _creer_reservation(client, cible["id"], "Voyageur Attente")
    assert echec.status_code == 409
    assert echec.json()["erreur"]["code"] == "LOUAGE_NON_RESERVABLE"


# --------------------------------------------------------------------------- #
# Cycle de vie complet d'une réservation
# --------------------------------------------------------------------------- #
def test_cycle_reservation_complet(client, jeton_agent, louage_libre):
    louage_id = louage_libre["id"]
    avant = _disponibilite(client, louage_id)

    creation = _creer_reservation(client, louage_id, "Fatma Bouaziz")
    assert creation.status_code == 201, creation.text
    assert creation.headers["Location"].startswith("/reservations/")
    reservation = creation.json()
    code = reservation["code"]
    assert reservation["etat"] == "TEMPORAIRE"
    assert reservation["expire_le"] is not None
    assert reservation["tarif_total_dt"] == pytest.approx(louage_libre["tarif_dt"])

    # La place est bloquée, pas encore réservée.
    apres_blocage = _disponibilite(client, louage_id)
    assert apres_blocage["places_bloquees"] == avant["places_bloquees"] + 1
    assert apres_blocage["places_libres"] == avant["places_libres"] - 1

    # Confirmation : blocage -> réservation.
    confirmation = client.patch(
        f"/reservations/{code}", json={"action": "confirmer"}, headers=CLE_SERVICE
    )
    assert confirmation.status_code == 200
    assert confirmation.json()["etat"] == "CONFIRMEE"
    apres_confirmation = _disponibilite(client, louage_id)
    assert apres_confirmation["places_bloquees"] == avant["places_bloquees"]
    assert apres_confirmation["places_reservees"] == avant["places_reservees"] + 1

    # Check-in : réservation -> passager présent.
    checkin = client.post(f"/reservations/{code}/check-in", headers=CLE_SERVICE)
    assert checkin.status_code == 200
    assert checkin.json()["etat"] == "CHECK_IN_EFFECTUE"
    apres_checkin = _disponibilite(client, louage_id)
    assert apres_checkin["places_reservees"] == avant["places_reservees"]
    assert apres_checkin["places_occupees"] == avant["places_occupees"] + 1

    # Le passager apparaît dans la liste des passagers du louage.
    passagers = client.get(f"/louages/{louage_id}/passagers", headers=CLE_SERVICE).json()
    assert any(p["nom"] == "Fatma Bouaziz" and p["origine"] == "RESERVATION"
               for p in passagers)


def test_annulation_libere_la_place(client, louage_libre):
    louage_id = louage_libre["id"]
    avant = _disponibilite(client, louage_id)
    code = _creer_reservation(client, louage_id, "Annulation Test").json()["code"]
    assert _disponibilite(client, louage_id)["places_libres"] == avant["places_libres"] - 1

    annulation = client.delete(
        f"/reservations/{code}", params={"motif": "test"}, headers=CLE_SERVICE
    )
    assert annulation.status_code == 200
    assert annulation.json()["etat"] == "ANNULEE"
    assert _disponibilite(client, louage_id)["places_libres"] == avant["places_libres"]


def test_annulation_idempotente(client, louage_libre):
    code = _creer_reservation(client, louage_libre["id"], "Double Annulation").json()["code"]
    premiere = client.delete(f"/reservations/{code}", headers=CLE_SERVICE)
    seconde = client.delete(f"/reservations/{code}", headers=CLE_SERVICE)
    assert premiere.status_code == 200
    assert seconde.status_code == 200
    assert seconde.json()["etat"] == "ANNULEE"


def test_confirmation_idempotente(client, louage_libre):
    code = _creer_reservation(client, louage_libre["id"], "Double Confirmation").json()["code"]
    corps = {"action": "confirmer"}
    une = client.patch(f"/reservations/{code}", json=corps, headers=CLE_SERVICE)
    deux = client.patch(f"/reservations/{code}", json=corps, headers=CLE_SERVICE)
    assert une.json()["etat"] == deux.json()["etat"] == "CONFIRMEE"
    assert une.json()["confirme_le"] == deux.json()["confirme_le"]
    client.delete(f"/reservations/{code}", headers=CLE_SERVICE)


def test_cle_idempotence_ne_cree_quune_reservation(client, louage_libre):
    louage_id = louage_libre["id"]
    avant = _disponibilite(client, louage_id)
    entetes = {**CLE_SERVICE, "Idempotency-Key": "test-idempotence-001"}
    corps = {"louage_id": louage_id, "nom_passager": "Idempotent Test"}
    une = client.post("/reservations", json=corps, headers=entetes)
    deux = client.post("/reservations", json=corps, headers=entetes)
    assert une.status_code == 201
    assert deux.status_code == 200, "La requête rejouée ne doit pas créer de réservation."
    assert une.json()["code"] == deux.json()["code"]
    assert _disponibilite(client, louage_id)["places_libres"] == avant["places_libres"] - 1
    client.delete(f"/reservations/{une.json()['code']}", headers=CLE_SERVICE)


def test_check_in_impossible_sans_confirmation(client, louage_libre):
    code = _creer_reservation(client, louage_libre["id"], "Sans Confirmation").json()["code"]
    reponse = client.post(f"/reservations/{code}/check-in", headers=CLE_SERVICE)
    assert reponse.status_code == 409
    assert reponse.json()["erreur"]["code"] == "RESERVATION_NON_CONFIRMEE"
    client.delete(f"/reservations/{code}", headers=CLE_SERVICE)


def test_action_patch_inconnue(client, louage_libre):
    code = _creer_reservation(client, louage_libre["id"], "Action Inconnue").json()["code"]
    reponse = client.patch(
        f"/reservations/{code}", json={"action": "teleporter"}, headers=CLE_SERVICE
    )
    assert reponse.status_code == 400
    client.delete(f"/reservations/{code}", headers=CLE_SERVICE)


def test_expiration_libere_la_place(client, louage_libre):
    """DUREE_BLOCAGE_SECONDES = 4 dans la configuration de test."""
    louage_id = louage_libre["id"]
    avant = _disponibilite(client, louage_id)
    code = _creer_reservation(client, louage_id, "Voyageur Absent").json()["code"]
    assert _disponibilite(client, louage_id)["places_libres"] == avant["places_libres"] - 1

    time.sleep(4.5)
    balayage = client.post("/admin/expirations", headers=CLE_ADMIN)
    assert balayage.status_code == 200
    assert code in balayage.json()["expirees"]

    reservation = client.get(f"/reservations/{code}", headers=CLE_SERVICE).json()
    assert reservation["etat"] == "EXPIREE"
    assert _disponibilite(client, louage_id)["places_libres"] == avant["places_libres"]

    refus = client.patch(
        f"/reservations/{code}", json={"action": "confirmer"}, headers=CLE_SERVICE
    )
    assert refus.status_code == 409
    assert refus.json()["erreur"]["code"] == "RESERVATION_EXPIREE"


# --------------------------------------------------------------------------- #
# Quota de réservation en ligne et capacité
# --------------------------------------------------------------------------- #
def test_quota_en_ligne_puis_capacite(client, jeton_agent):
    """Le quota en ligne protège des places pour les voyageurs physiques."""
    louages = client.get(
        "/louages", params={"destination": "Mahdia", "actifs_seulement": True},
        headers=CLE_SERVICE,
    ).json()
    cible = next(l for l in louages if l["etat"] == "EN_REMPLISSAGE")
    louage_id = cible["id"]
    capacite = cible["disponibilite"]["places_capacite"]
    quota = cible["disponibilite"]["quota_en_ligne_restant"]
    assert quota < capacite, "Le quota en ligne doit être inférieur à la capacité."

    codes = []
    for i in range(quota):
        reponse = _creer_reservation(client, louage_id, f"En ligne {i}")
        assert reponse.status_code == 201, reponse.text
        codes.append(reponse.json()["code"])

    refus = _creer_reservation(client, louage_id, "En ligne hors quota")
    assert refus.status_code == 409
    assert refus.json()["erreur"]["code"] == "QUOTA_EN_LIGNE_ATTEINT"

    # Les places restantes sont attribuables au guichet (voyageurs physiques).
    restantes = _disponibilite(client, louage_id)["places_libres"]
    assert restantes == capacite - quota
    for i in range(restantes):
        reponse = client.post(
            f"/louages/{louage_id}/passagers",
            json={"nom": f"Physique {i}", "nb_places": 1},
            headers=jeton_agent,
        )
        assert reponse.status_code == 201, reponse.text

    final = _disponibilite(client, louage_id)
    assert final["places_libres"] == 0
    assert final["etat"] == "COMPLET", "Toutes les places attribuées => COMPLET"

    depassement = client.post(
        f"/louages/{louage_id}/passagers", json={"nom": "Un de trop"}, headers=jeton_agent
    )
    assert depassement.status_code == 409
    assert depassement.json()["erreur"]["code"] in (
        "CAPACITE_DEPASSEE", "LOUAGE_NON_RESERVABLE"
    )

    # COMPLET n'est pas PRET_A_PARTIR : des voyageurs ne sont pas encore là.
    detail = client.get(f"/louages/{louage_id}", headers=CLE_SERVICE).json()
    assert detail["etat"] == "COMPLET"
    assert detail["disponibilite"]["places_occupees"] < capacite


def test_etats_presque_complet_et_pret_a_partir(client, jeton_agent):
    louages = client.get(
        "/louages", params={"destination": "Kairouan", "actifs_seulement": True},
        headers=CLE_SERVICE,
    ).json()
    cible = next(l for l in louages if l["etat"] == "EN_REMPLISSAGE")
    louage_id = cible["id"]
    capacite = cible["disponibilite"]["places_capacite"]
    occupees = cible["disponibilite"]["places_occupees"]

    etats_observes = []
    for i in range(capacite - occupees):
        client.post(
            f"/louages/{louage_id}/passagers",
            json={"nom": f"Passager K{i}", "nb_places": 1}, headers=jeton_agent,
        )
        etats_observes.append(
            client.get(f"/louages/{louage_id}", headers=CLE_SERVICE).json()["etat"]
        )

    assert "PRESQUE_COMPLET" in etats_observes
    assert etats_observes[-1] == "PRET_A_PARTIR", (
        "Tous les passagers présents => PRET_A_PARTIR"
    )


# --------------------------------------------------------------------------- #
# Départ et file d'attente
# --------------------------------------------------------------------------- #
def test_depart_refuse_si_non_pret(client, jeton_agent):
    louages = client.get(
        "/louages", params={"destination": "Sousse", "actifs_seulement": True},
        headers=CLE_SERVICE,
    ).json()
    cible = next(l for l in louages if l["etat"] == "EN_REMPLISSAGE")
    reponse = client.post(
        f"/louages/{cible['id']}/depart", json={"force": False}, headers=jeton_agent
    )
    assert reponse.status_code == 409
    assert reponse.json()["erreur"]["code"] == "DEPART_IMPOSSIBLE"


def test_depart_puis_promotion_du_suivant(client, jeton_agent):
    """Quand un véhicule part, le suivant de la file commence son remplissage."""
    louages = client.get(
        "/louages", params={"destination": "Kairouan", "actifs_seulement": True},
        headers=CLE_SERVICE,
    ).json()
    partant = next(
        l for l in louages
        if l["etat"] in ("PRET_A_PARTIR", "COMPLET", "PRESQUE_COMPLET", "EN_REMPLISSAGE")
    )
    suivant_attendu = next(
        (l for l in louages if l["etat"] == "EN_ATTENTE"), None
    )

    depart = client.post(
        f"/louages/{partant['id']}/depart",
        json={"force": True, "motif": "test automatisé"}, headers=jeton_agent,
    )
    assert depart.status_code == 200, depart.text
    corps = depart.json()
    assert corps["etat"] == "EN_TRAJET"
    assert corps["depart_le"] is not None
    assert corps["duree_remplissage_minutes"] is not None

    if suivant_attendu is not None:
        assert corps["louage_suivant"] == suivant_attendu["id"]
        promu = client.get(f"/louages/{suivant_attendu['id']}", headers=CLE_SERVICE).json()
        assert promu["etat"] == "EN_REMPLISSAGE"
        assert promu["remplissage_debut_le"] is not None

    # Le départ est historisé.
    historique = client.get(
        "/historique", params={"destination": "Kairouan", "limite": 5}, headers=CLE_SERVICE
    ).json()
    assert any(h["origine"] == "REEL" for h in historique)

    # Plus aucune réservation possible sur un louage parti.
    refus = _creer_reservation(client, partant["id"], "Trop tard")
    assert refus.status_code == 409
    assert refus.json()["erreur"]["code"] == "LOUAGE_DEJA_PARTI"

    # Arrivée
    arrivee = client.post(f"/louages/{partant['id']}/arrivee", json={}, headers=jeton_agent)
    assert arrivee.status_code == 200
    assert arrivee.json()["etat"] == "ARRIVE"
    # Transition interdite : un louage arrivé ne peut pas repartir.
    rejet = client.post(f"/louages/{partant['id']}/depart", json={}, headers=jeton_agent)
    assert rejet.status_code == 409


def test_depart_force_libere_les_absents(client, jeton_agent):
    louages = client.get(
        "/louages", params={"destination": "Tunis", "actifs_seulement": True},
        headers=CLE_SERVICE,
    ).json()
    cible = next(l for l in louages if l["etat"] == "EN_REMPLISSAGE")
    louage_id = cible["id"]
    capacite = cible["disponibilite"]["places_capacite"]

    # Un voyageur réserve et confirme mais ne se présente pas.
    code = _creer_reservation(client, louage_id, "Absent Confirmé").json()["code"]
    client.patch(f"/reservations/{code}", json={"action": "confirmer"}, headers=CLE_SERVICE)

    # Assez de voyageurs physiques pour autoriser un départ forcé.
    presents = client.get(f"/louages/{louage_id}", headers=CLE_SERVICE).json()
    minimum = 5
    for i in range(minimum - presents["disponibilite"]["places_occupees"]):
        reponse = client.post(
            f"/louages/{louage_id}/passagers",
            json={"nom": f"Present T{i}"}, headers=jeton_agent,
        )
        assert reponse.status_code == 201, reponse.text

    depart = client.post(
        f"/louages/{louage_id}/depart",
        json={"force": True, "motif": "voyageur absent"}, headers=jeton_agent,
    )
    assert depart.status_code == 200, depart.text
    assert code in depart.json()["reservations_liberees"]

    reservation = client.get(f"/reservations/{code}", headers=CLE_SERVICE).json()
    assert reservation["etat"] == "EXPIREE"
    assert "absent" in (reservation["motif"] or "").lower()
    assert depart.json()["disponibilite"]["places_occupees"] <= capacite


def test_depart_force_refuse_si_trop_peu_de_passagers(client, jeton_agent):
    louages = client.get(
        "/louages", params={"destination": "Gabès", "actifs_seulement": True},
        headers=CLE_SERVICE,
    ).json()
    cible = next(l for l in louages if l["etat"] == "EN_REMPLISSAGE")
    if cible["disponibilite"]["places_occupees"] >= 5:
        pytest.skip("Le louage a déjà atteint le minimum de départ forcé.")
    reponse = client.post(
        f"/louages/{cible['id']}/depart", json={"force": True}, headers=jeton_agent
    )
    assert reponse.status_code == 409
    assert reponse.json()["erreur"]["code"] == "DEPART_IMPOSSIBLE"
    assert "minimum" in reponse.json()["erreur"]["message"].lower()


# --------------------------------------------------------------------------- #
# Estimation statistique
# --------------------------------------------------------------------------- #
def test_estimation_statistique_explicable(client, louage_libre):
    reponse = client.get(f"/louages/{louage_libre['id']}/estimation", headers=CLE_SERVICE)
    assert reponse.status_code == 200
    estimation = reponse.json()
    assert estimation["qualite"] in ("SUFFISANTE", "FAIBLE", "INSUFFISANTE")
    assert estimation["explication"]
    assert estimation["methode"]
    if estimation["minutes_estimees"] is not None:
        assert estimation["taux_arrivee_par_heure"] > 0
        assert estimation["minutes_min"] <= estimation["minutes_estimees"] <= estimation["minutes_max"]
    else:
        # Aucune estimation arbitraire n'est produite.
        assert estimation["qualite"] in ("INSUFFISANTE", "FAIBLE")


def test_estimation_sans_objet_apres_depart(client, jeton_agent):
    louages = client.get("/louages", params={"etat": "ARRIVE"}, headers=CLE_SERVICE).json()
    if not louages:
        pytest.skip("Aucun louage arrivé à ce stade des tests.")
    estimation = client.get(
        f"/louages/{louages[0]['id']}/estimation", headers=CLE_SERVICE
    ).json()
    assert estimation["minutes_estimees"] is None
    assert estimation["qualite"] == "INSUFFISANTE"


def test_statistiques_frequentation(client, jeton_agent):
    reponse = client.get("/statistiques/frequentation", headers=jeton_agent)
    assert reponse.status_code == 200
    stats = reponse.json()
    assert stats["total"]["departs"] > 0
    assert 0 < stats["total"]["taux_occupation_moyen"] <= 1
    assert stats["par_destination"]
    assert stats["par_creneau"]


def test_taux_arrivee_mesure(client, jeton_agent):
    reponse = client.get("/statistiques/taux-arrivee", headers=jeton_agent)
    assert reponse.status_code == 200
    for mesure in reponse.json():
        assert mesure["taux_par_heure"] >= 0
        assert mesure["methode"]


def test_tableau_de_bord_agent(client, jeton_agent):
    reponse = client.get("/statistiques/tableau-bord", headers=jeton_agent)
    assert reponse.status_code == 200
    corps = reponse.json()
    assert corps["station_id"] == "sfax"
    assert "regles_metier" in corps
    assert corps["regles_metier"]["quota_reservation_en_ligne"] > 0


# --------------------------------------------------------------------------- #
# Référentiel (agent)
# --------------------------------------------------------------------------- #
def test_gestion_referentiel(client, jeton_agent):
    chauffeur = client.post(
        "/chauffeurs",
        json={"nom": "Nouveau Chauffeur", "telephone": "+216 90 000 000",
              "numero_permis": "SFX-P-TEST-1"},
        headers=jeton_agent,
    )
    assert chauffeur.status_code == 201, chauffeur.text
    doublon = client.post(
        "/chauffeurs",
        json={"nom": "Doublon", "telephone": "+216 90 000 001",
              "numero_permis": "SFX-P-TEST-1"},
        headers=jeton_agent,
    )
    assert doublon.status_code == 409

    vehicule = client.post(
        "/vehicules",
        json={"immatriculation": "199 TU 0001", "modele": "Test Van", "capacite": 8,
              "chauffeur_id": chauffeur.json()["id"]},
        headers=jeton_agent,
    )
    assert vehicule.status_code == 201, vehicule.text

    destination = client.post(
        "/destinations",
        json={"ville": "Médenine", "distance_km": 210.0, "duree_minutes": 170,
              "tarif_dt": 18.0},
        headers=jeton_agent,
    )
    assert destination.status_code == 201, destination.text

    louage = client.post(
        "/louages",
        params={"vehicule_id": vehicule.json()["id"],
                "destination_id": destination.json()["id"]},
        headers=jeton_agent,
    )
    assert louage.status_code == 201, louage.text
    assert louage.json()["etat"] == "EN_REMPLISSAGE", (
        "Premier véhicule de la file => remplissage immédiat"
    )

    doublon_file = client.post(
        "/louages",
        params={"vehicule_id": vehicule.json()["id"],
                "destination_id": destination.json()["id"]},
        headers=jeton_agent,
    )
    assert doublon_file.status_code == 409
    assert doublon_file.json()["erreur"]["code"] == "VEHICULE_DEJA_EN_FILE"


def test_vehicule_indisponible_annule_les_reservations(client, jeton_agent):
    destination = client.post(
        "/destinations",
        json={"ville": "Tataouine", "distance_km": 260.0, "duree_minutes": 200,
              "tarif_dt": 21.0},
        headers=jeton_agent,
    ).json()
    vehicule = client.post(
        "/vehicules",
        json={"immatriculation": "199 TU 0002", "modele": "Test Van 2", "capacite": 8},
        headers=jeton_agent,
    ).json()
    louage = client.post(
        "/louages",
        params={"vehicule_id": vehicule["id"], "destination_id": destination["id"]},
        headers=jeton_agent,
    ).json()

    code = _creer_reservation(client, louage["id"], "Réservation Perdue").json()["code"]
    panne = client.post(
        f"/louages/{louage['id']}/indisponible",
        params={"motif": "panne moteur"}, headers=jeton_agent,
    )
    assert panne.status_code == 200
    assert panne.json()["etat"] == "INDISPONIBLE"
    reservation = client.get(f"/reservations/{code}", headers=CLE_SERVICE).json()
    assert reservation["etat"] == "ANNULEE"
    assert "indisponible" in reservation["motif"]


# --------------------------------------------------------------------------- #
# Événements (outbox)
# --------------------------------------------------------------------------- #
def test_evenements_publies(client, jeton_agent, louage_libre):
    code = _creer_reservation(client, louage_libre["id"], "Événement Test").json()["code"]
    client.patch(f"/reservations/{code}", json={"action": "confirmer"}, headers=CLE_SERVICE)
    journal = client.get("/evenements", headers=jeton_agent).json()
    types = [e["type"] for e in journal["derniers"]]
    assert "ReservationCreee" in types
    assert "ReservationConfirmee" in types
    for evenement in journal["derniers"]:
        assert evenement["event_id"]
        assert evenement["station_id"] == "sfax"
        assert evenement["horodatage"]
    client.delete(f"/reservations/{code}", headers=CLE_SERVICE)
