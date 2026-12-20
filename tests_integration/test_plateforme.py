# -*- coding: utf-8 -*-
"""Intégration : la plateforme face à deux stations de protocoles différents.

Ce que ces tests établissent :

* les données exposées par la plateforme viennent des stations, et d'elles
  seules — on modifie la station, on relit la plateforme ;
* un seul modèle pivot sort des deux adaptateurs, SOAP et REST confondus ;
* le graphe des liaisons est construit à partir des trajets publiés, pas
  d'une table écrite à la main ;
* la plateforme dit ce qu'elle ne sait pas au lieu de le deviner.
"""
from __future__ import annotations

import pytest

from tests_integration.outils import Client, attendre, identifiant


# --------------------------------------------------------------------------- #
# Origine des données
# --------------------------------------------------------------------------- #
def test_les_villes_du_reseau_viennent_des_stations(plateforme: Client,
                                                    gafsa: Client,
                                                    sfax: Client) -> None:
    """Aucune ville n'est écrite dans la configuration de la plateforme."""
    publiees = set(plateforme.get("/reseau", parametres={"rafraichir": True})["villes"])
    attendues = {d["ville"] for d in gafsa.get("/destinations") if d["actif"]}
    attendues |= {d["ville"] for d in sfax.get("/destinations") if d["actif"]}
    attendues |= {"Gafsa", "Sfax"}        # les villes de départ des stations
    assert publiees == attendues, (
        f"Écart entre la plateforme et les stations : {publiees ^ attendues}")


def test_les_destinations_desservies_depuis_une_ville(plateforme: Client,
                                                      gafsa: Client) -> None:
    """« Depuis Gafsa, où peut-on aller ? » — la réponse vient de la station."""
    depuis_gafsa = plateforme.get("/destinations", parametres={"ville": "Gafsa"})
    assert depuis_gafsa["ville_depart"] == "Gafsa"
    directes = {d["ville"] for d in depuis_gafsa["destinations"] if d["direct"]}
    attendues = {d["ville"] for d in gafsa.get("/destinations") if d["actif"]}
    assert directes == attendues, f"Écart : {directes ^ attendues}"
    for destination in depuis_gafsa["destinations"]:
        if destination["direct"]:
            assert destination["station_depart"] == "gafsa"
            assert destination["segments"] == 1
        else:
            # Une ville atteinte par correspondance n'a ni tarif ni durée
            # propres : la plateforme ne les invente pas avant la recherche.
            assert destination["segments"] >= 2
            assert destination["tarif_dt"] is None


def test_une_destination_ajoutee_par_une_station_apparait(
        plateforme: Client, administration: Client, sfax: Client) -> None:
    """Preuve que le catalogue n'est pas figé dans la plateforme.

    On crée une destination à Sfax par son propre service, on invalide le
    cache du graphe, et la plateforme la propose sans qu'on ait touché à un
    seul fichier de configuration.
    """
    ville = f"Ville-Test-{identifiant('')[-6:]}"
    creee = sfax.post("/destinations", {
        "ville": ville, "distance_km": 42.0, "duree_minutes": 50,
        "tarif_dt": 7.5})
    try:
        administration.post("/admin/graphe/invalider")
        villes = set(plateforme.get("/reseau",
                                    parametres={"rafraichir": True})["villes"])
        assert ville in villes, (
            "La plateforme n'a pas repris la destination publiée par Sfax.")
    finally:
        # La station modifie ses destinations par paramètres de requête.
        sfax.patch(f"/destinations/{creee['id']}", parametres={"actif": False})
        administration.post("/admin/graphe/invalider")
        restantes = set(plateforme.get("/reseau",
                                       parametres={"rafraichir": True})["villes"])
        assert ville not in restantes, (
            "Une destination désactivée par la station reste proposée.")


def test_le_reseau_decrit_le_graphe_construit(plateforme: Client) -> None:
    reseau = plateforme.get("/reseau")
    assert reseau["nb_villes"] >= 2
    assert reseau["nb_trajets"] >= 2
    assert set(reseau["stations_interrogees"]) == {"gafsa", "sfax"}


# --------------------------------------------------------------------------- #
# Modèle pivot
# --------------------------------------------------------------------------- #
def test_les_deux_protocoles_donnent_la_meme_forme(plateforme: Client) -> None:
    """SOAP et REST entrent par deux adaptateurs, sortent en un seul modèle."""
    louages = plateforme.get("/louages")["louages"]
    par_station = {}
    for louage in louages:
        par_station.setdefault(louage["station_id"], []).append(louage)
    assert {"gafsa", "sfax"} <= set(par_station), (
        f"Stations représentées : {sorted(par_station)}")

    champs_attendus = {"id", "station_id", "ville_depart", "destination",
                       "etat", "tarif_dt", "duree_minutes", "disponibilite",
                       "protocole", "places_reservables_en_ligne"}
    for station, liste in par_station.items():
        for louage in liste:
            manquants = champs_attendus - set(louage)
            assert not manquants, (
                f"Champs absents du modèle pivot pour {station} : {manquants}")
            assert louage["id"].startswith(f"{station}:"), (
                "Les identifiants doivent être globalement uniques.")
    assert {l["protocole"] for l in louages} == {"SOAP", "REST"}, (
        "Le modèle pivot doit porter les deux protocoles d'origine.")


def test_les_tarifs_composes_additionnent_les_tarifs_publies(
        plateforme: Client) -> None:
    tarifs = plateforme.get("/tarifs")
    directs = {(t["ville_depart"], t["ville_arrivee"]): t["tarif_dt"]
               for t in tarifs["tarifs_directs"]}
    assert directs, "Aucun tarif direct publié."
    composes = tarifs["tarifs_composes"]
    assert composes, "Aucun tarif composé : la composition n'est pas exercée."
    for compose in composes:
        somme = sum(segment["tarif_dt"] for segment in compose["segments"])
        assert abs(compose["tarif_dt"] - somme) < 0.001, (
            "Un tarif composé doit être la somme des tarifs publiés, sans "
            "marge inventée.")
        for segment in compose["segments"]:
            cle = (segment["ville_depart"], segment["ville_arrivee"])
            assert abs(directs[cle] - segment["tarif_dt"]) < 0.001, (
                f"Le segment {cle} ne reprend pas le tarif publié.")


# --------------------------------------------------------------------------- #
# Recherche d'itinéraires
# --------------------------------------------------------------------------- #
def test_recherche_directe_sur_une_seule_station(plateforme: Client) -> None:
    resultat = plateforme.post("/recherche", {
        "ville_depart": "Gafsa", "ville_arrivee": "Sfax", "nb_places": 1})
    assert resultat["itineraires"], resultat["diagnostic"]
    direct = resultat["itineraires"][0]
    assert direct["type"] == "DIRECT"
    assert direct["nb_correspondances"] == 0
    assert direct["stations"] == ["gafsa"]
    assert direct["protocoles"] == ["SOAP"]


def test_recherche_avec_correspondance_traverse_les_deux_stations(
        plateforme: Client) -> None:
    """Gabès n'est desservie que depuis Sfax : l'itinéraire est composé."""
    resultat = plateforme.post("/recherche", {
        "ville_depart": "Gafsa", "ville_arrivee": "Gabès", "nb_places": 1,
        "inclure_non_garantis": True})
    assert resultat["itineraires"], resultat["diagnostic"]
    compose = resultat["itineraires"][0]
    assert compose["nb_correspondances"] == 1
    assert compose["stations"] == ["gafsa", "sfax"]
    assert set(compose["protocoles"]) == {"SOAP", "REST"}, (
        "Une correspondance Gafsa→Sfax→Gabès mobilise les deux protocoles.")
    assert len(compose["segments"]) == 2


def test_une_liaison_inexistante_est_annoncee_comme_telle(
        plateforme: Client) -> None:
    """Pas d'itinéraire inventé : un refus explicite, avec les villes connues."""
    reponse = plateforme.brut("POST", "/recherche", corps={
        "ville_depart": "Gafsa", "ville_arrivee": "Paris", "nb_places": 1})
    assert reponse.status_code == 404, reponse.text
    erreur = reponse.json()["erreur"]
    assert erreur["code"] == "ITINERAIRE_INTROUVABLE"
    assert "Paris" in erreur["message"]
    assert erreur["details"]["villes_connues"], (
        "Le refus doit indiquer ce que la plateforme sait desservir.")


def test_la_recherche_porte_un_identifiant_de_correlation(
        plateforme: Client) -> None:
    """Une recherche se retrouve dans le journal technique par corrélation."""
    correlation = identifiant("recherche")
    plateforme.post("/recherche", {
        "ville_depart": "Gafsa", "ville_arrivee": "Sfax", "nb_places": 1},
        entetes={"X-Correlation-Id": correlation})
    trace = attendre(
        lambda: plateforme.get(f"/supervision/correlations/{correlation}"),
        message="la corrélation n'apparaît pas dans le journal")
    assert trace["appels"], trace
    protocoles = {appel["protocole"] for appel in trace["appels"]}
    assert protocoles & {"SOAP", "REST"}, protocoles


def test_le_journal_technique_enregistre_les_appels_sortants(
        plateforme: Client) -> None:
    avant = plateforme.get("/supervision/appels/statistiques")["appels"]
    plateforme.post("/recherche", {
        "ville_depart": "Sfax", "ville_arrivee": "Tunis", "nb_places": 1})
    apres = plateforme.get("/supervision/appels/statistiques")["appels"]
    assert apres > avant, (
        "Une recherche doit laisser une trace d'appels aux stations.")


def test_le_tri_demande_est_respecte(plateforme: Client) -> None:
    resultat = plateforme.post("/recherche", {
        "ville_depart": "Gafsa", "ville_arrivee": "Tunis", "nb_places": 1,
        "tri": "ECONOMIQUE", "inclure_non_garantis": True})
    tarifs = [i["tarif_total_dt"] for i in resultat["itineraires"]]
    assert tarifs == sorted(tarifs), f"Tri économique non respecté : {tarifs}"


def test_une_recherche_de_places_multiples_filtre_les_louages_trop_pleins(
        plateforme: Client) -> None:
    """Demander 4 places ne doit jamais proposer un louage qui n'en a que 2."""
    resultat = plateforme.post("/recherche", {
        "ville_depart": "Gafsa", "ville_arrivee": "Sfax", "nb_places": 4,
        "inclure_non_garantis": True})
    for itineraire in resultat["itineraires"]:
        if not itineraire["reservable_integralement"]:
            continue
        for segment in itineraire["segments"]:
            assert segment["places_reservables"] >= 4, segment


# --------------------------------------------------------------------------- #
# Estimations : jamais au-delà de ce que les données permettent
# --------------------------------------------------------------------------- #
def test_les_estimations_portent_leur_niveau_de_fiabilite(
        plateforme: Client) -> None:
    estimations = plateforme.get(
        "/estimations", parametres={"destination": "Sfax"})["estimations"]
    assert estimations, "Aucune estimation exposée."
    for estimation in estimations:
        assert estimation["qualite"] in {"SUFFISANTE", "FAIBLE", "INSUFFISANTE"}
        if estimation["qualite"] == "INSUFFISANTE":
            assert estimation["minutes_estimees"] is None, (
                "Une estimation insuffisante ne doit pas afficher de valeur.")
        else:
            assert estimation["observations"] >= 1, (
                "Une estimation chiffrée doit reposer sur des observations.")


def test_l_estimation_d_un_louage_vient_de_sa_station(plateforme: Client,
                                                      gafsa: Client) -> None:
    louage = gafsa.get("/louages", parametres={"actifs_seulement": True})[0]
    estimation = plateforme.get(f"/louages/{louage['id']}/estimation")
    reference = gafsa.get(f"/louages/{louage['id']}/estimation")
    assert estimation["qualite"] == reference["qualite"]
    assert estimation["station_id"] == "gafsa"


# --------------------------------------------------------------------------- #
# Supervision
# --------------------------------------------------------------------------- #
def test_la_supervision_ne_divulgue_aucun_secret(plateforme: Client) -> None:
    from tests_integration.outils import ADRESSES
    secrets = (ADRESSES.cle_admin_plateforme, ADRESSES.cle_service_gafsa,
               ADRESSES.cle_service_sfax, ADRESSES.cle_webhook)
    for chemin in ("/supervision/integration", "/supervision/stations",
                   "/supervision/contrats", "/sante"):
        texte = plateforme.brut("GET", chemin).text
        for secret in secrets:
            assert secret not in texte, f"Secret exposé par {chemin}."


def test_la_supervision_est_protegee_en_ecriture(plateforme: Client) -> None:
    """Les opérations d'administration refusent un appelant anonyme."""
    for chemin in ("/admin/reinitialiser", "/admin/journal/vider",
                   "/admin/graphe/invalider"):
        reponse = plateforme.brut("POST", chemin, sans_authentification=True)
        assert reponse.status_code in (401, 403), (
            f"{chemin} accepte un appel non authentifié.")


@pytest.mark.parametrize("chemin", [
    "/supervision/appels", "/supervision/graphe", "/supervision/saga",
    "/supervision/evenements", "/supervision/demande", "/supervision/departs",
    "/supervision/temps-reel",
])
def test_les_vues_de_supervision_repondent(plateforme: Client,
                                           chemin: str) -> None:
    assert plateforme.get(chemin) is not None
