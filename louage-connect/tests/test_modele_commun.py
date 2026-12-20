# -*- coding: utf-8 -*-
"""Tests du modèle commun, du disjoncteur et du journal technique.

Ces tests ne font aucun appel réseau : ils vérifient les règles que la
plateforme applique elle-même aux réponses des stations.
"""
from __future__ import annotations

import time

import pytest

from app.adaptateurs.base import Disjoncteur
from app.core import journal
from app.core.errors import CAUSES_REPRISABLES, ErreurStation, statut_http_pour
from app.modele.commun import (
    ETATS_RESERVABLES,
    Disponibilite,
    EstimationAttente,
    Reservation,
)


def disponibilite(**surcharges) -> Disponibilite:
    valeurs = dict(louage_id="gafsa:1", places_capacite=8, places_libres=4,
                   places_bloquees=1, places_reservees=2, places_occupees=1,
                   quota_en_ligne_restant=6, reservable=True,
                   etat="EN_REMPLISSAGE")
    valeurs.update(surcharges)
    return Disponibilite(**valeurs)


# --------------------------------------------------------------------------- #
# Places réellement réservables à distance
# --------------------------------------------------------------------------- #
def test_quota_limite_les_places_reservables() -> None:
    """Le quota en ligne protège des places pour le guichet de la station."""
    assert disponibilite(places_libres=6, quota_en_ligne_restant=2
                         ).places_reservables_en_ligne == 2
    assert disponibilite(places_libres=1, quota_en_ligne_restant=5
                         ).places_reservables_en_ligne == 1


def test_louage_non_reservable_n_offre_aucune_place() -> None:
    indisponible = disponibilite(places_libres=4, reservable=False,
                                 etat="PRET_A_PARTIR")
    assert indisponible.places_reservables_en_ligne == 0


def test_quota_negatif_ne_produit_jamais_de_place() -> None:
    assert disponibilite(quota_en_ligne_restant=-1
                         ).places_reservables_en_ligne == 0


def test_etats_reservables() -> None:
    assert "EN_REMPLISSAGE" in ETATS_RESERVABLES
    assert "PRESQUE_COMPLET" in ETATS_RESERVABLES
    assert "COMPLET" not in ETATS_RESERVABLES
    assert "EN_TRAJET" not in ETATS_RESERVABLES


# --------------------------------------------------------------------------- #
# Réservations
# --------------------------------------------------------------------------- #
def reservation(etat: str) -> Reservation:
    return Reservation(code="GFS-ABC123", station_id="gafsa", louage_id="gafsa:1",
                       destination="Sfax", ville_depart="Gafsa",
                       nom_passager="Test", nb_places=1, etat=etat,
                       source="EN_LIGNE", tarif_total_dt=15.0,
                       cree_le="2026-04-01T08:00:00+00:00")


@pytest.mark.parametrize("etat,active", [
    ("TEMPORAIRE", True), ("CONFIRMEE", True), ("CHECK_IN_EFFECTUE", True),
    ("EXPIREE", False), ("ANNULEE", False), ("UTILISEE", False),
])
def test_reservation_active(etat: str, active: bool) -> None:
    assert reservation(etat).active is active


@pytest.mark.parametrize("etat,annulable", [
    ("TEMPORAIRE", True), ("CONFIRMEE", True),
    ("CHECK_IN_EFFECTUE", False), ("EXPIREE", False), ("ANNULEE", False),
])
def test_compensation_utile_seulement_si_la_place_est_encore_tenue(
        etat: str, annulable: bool) -> None:
    """Annuler une réservation déjà clôturée n'a aucun effet compensatoire."""
    assert reservation(etat).annulable is annulable


# --------------------------------------------------------------------------- #
# Estimation statistique
# --------------------------------------------------------------------------- #
def estimation(**surcharges) -> EstimationAttente:
    valeurs = dict(louage_id="sfax:2", destination="Tunis", places_manquantes=3,
                   qualite="SUFFISANTE", methode="places / taux d'arrivée",
                   observations=40, explication="…", minutes_estimees=45.0)
    valeurs.update(surcharges)
    return EstimationAttente(**valeurs)


def test_estimation_exploitable() -> None:
    assert estimation().exploitable is True


def test_estimation_sans_donnees_n_est_pas_exploitable() -> None:
    """Quand la station manque d'observations, aucune minute n'est inventée."""
    assert estimation(qualite="INSUFFISANTE", minutes_estimees=None,
                      observations=0).exploitable is False
    assert estimation(minutes_estimees=None).exploitable is False


# --------------------------------------------------------------------------- #
# Classement des échecs de station
# --------------------------------------------------------------------------- #
def erreur(cause: str) -> ErreurStation:
    return ErreurStation("gafsa", "ReserverPlace", cause, "échec de test")


@pytest.mark.parametrize("cause", CAUSES_REPRISABLES)
def test_causes_techniques_reprisables(cause: str) -> None:
    assert erreur(cause).reprisable is True


def test_refus_metier_non_reprisable() -> None:
    """Une station qui refuse a répondu : réessayer serait inutile."""
    assert erreur("FAUTE_METIER").reprisable is False
    assert erreur("CIRCUIT_OUVERT").reprisable is False


def test_etat_indetermine_apres_delai_depasse() -> None:
    """Après un délai dépassé, on ignore si la station a traité la demande."""
    assert erreur("DELAI_DEPASSE").indeterminee is True
    assert erreur("REPONSE_INVALIDE").indeterminee is True
    assert erreur("INJOIGNABLE").indeterminee is False
    assert erreur("FAUTE_METIER").indeterminee is False


def test_statut_http_expose() -> None:
    assert statut_http_pour(erreur("FAUTE_METIER")) == 409
    assert statut_http_pour(erreur("DELAI_DEPASSE")) == 504
    assert statut_http_pour(erreur("INJOIGNABLE")) == 502


def test_cause_inconnue_devient_erreur_serveur() -> None:
    assert erreur("N_IMPORTE_QUOI").cause == "ERREUR_SERVEUR"


# --------------------------------------------------------------------------- #
# Disjoncteur
# --------------------------------------------------------------------------- #
def test_disjoncteur_s_ouvre_au_seuil() -> None:
    disjoncteur = Disjoncteur(seuil=3, duree_s=60)
    assert disjoncteur.ouvert is False
    disjoncteur.echec()
    disjoncteur.echec()
    assert disjoncteur.ouvert is False
    disjoncteur.echec()
    assert disjoncteur.ouvert is True
    assert disjoncteur.etat()["etat"] == "OUVERT"


def test_un_succes_referme_le_circuit() -> None:
    disjoncteur = Disjoncteur(seuil=2, duree_s=60)
    disjoncteur.echec()
    disjoncteur.succes()
    disjoncteur.echec()
    assert disjoncteur.ouvert is False


def test_disjoncteur_se_referme_apres_la_duree() -> None:
    disjoncteur = Disjoncteur(seuil=1, duree_s=0.2)
    disjoncteur.echec()
    assert disjoncteur.ouvert is True
    time.sleep(0.25)
    assert disjoncteur.ouvert is False
    assert disjoncteur.etat()["echecs_consecutifs"] == 0


# --------------------------------------------------------------------------- #
# Journal technique
# --------------------------------------------------------------------------- #
def test_journal_mesure_et_filtre() -> None:
    journal.enregistrer("gafsa", "SOAP", "GetTrajets", "http://x/ws",
                        succes=True, duree_ms=12.5, correlation_id="c-1",
                        persister=False)
    journal.enregistrer("sfax", "REST", "GetTrajets", "http://y/trajets",
                        succes=False, duree_ms=500.0, cause="DELAI_DEPASSE",
                        correlation_id="c-2", persister=False)
    stats = journal.statistiques()
    assert stats["appels"] == 2
    assert stats["succes"] == 1 and stats["echecs"] == 1
    assert {s["station_id"] for s in stats["par_station"]} == {"gafsa", "sfax"}
    assert len(journal.derniers(correlation_id="c-1")) == 1
    assert len(journal.derniers(succes=False)) == 1


def test_journal_masque_les_secrets() -> None:
    enveloppe = ("<st:Authentification><st:cleService>dev-cle-service-gafsa"
                 "</st:cleService></st:Authentification>")
    appel = journal.enregistrer("gafsa", "SOAP", "GetSante", "http://x/ws",
                                succes=True, duree_ms=1.0,
                                requete_brute=enveloppe, persister=False)
    assert "dev-cle-service-gafsa" not in (appel.requete_brute or "")
    assert "de" in (appel.requete_brute or "")  # début conservé, reste masqué

    corps = '{"mot_de_passe": "agent-gafsa-2026"}'
    appel = journal.enregistrer("sfax", "REST", "Auth", "http://y/auth",
                                succes=True, duree_ms=1.0,
                                requete_brute=corps, persister=False)
    assert "agent-gafsa-2026" not in (appel.requete_brute or "")


def test_journal_vide_sans_appel() -> None:
    assert journal.statistiques()["appels"] == 0
