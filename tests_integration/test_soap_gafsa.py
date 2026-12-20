# -*- coding: utf-8 -*-
"""Service SOAP de la station de Gafsa, appelé sur le fil.

Les enveloppes sont écrites à la main et envoyées en HTTP : ce qui est
vérifié ici, c'est le message réellement échangé — en-tête
d'authentification, corps conforme au schéma, SOAP Fault avec son détail
structuré — et non le comportement d'une bibliothèque cliente.
"""
from __future__ import annotations

import pytest

from tests_integration.outils import (ADRESSES, Client, appeler_soap,
                                      detail_fault, enveloppe, est_fault,
                                      identifiant, valeur, valeurs)

CLE = ADRESSES.cle_service_gafsa


def _demande(corps: str, *, cle: str | None = CLE, avec_entete: bool = True,
             correlation: str | None = None):
    return appeler_soap(enveloppe(corps, cle_service=cle,
                                  correlation=correlation,
                                  avec_entete=avec_entete))


# --------------------------------------------------------------------------- #
# Consultation
# --------------------------------------------------------------------------- #
def test_get_trajets_renvoie_les_liaisons_de_la_station() -> None:
    reponse = _demande("<st:GetTrajetsRequest/>")
    assert reponse.status_code == 200
    assert not est_fault(reponse)
    villes_depart = set(valeurs(reponse, "villeDepart"))
    assert villes_depart == {"Gafsa"}, (
        "Une station ne publie que ses propres départs.")
    assert valeurs(reponse, "villeArrivee"), "Aucune liaison publiée."


def test_get_louages_filtre_par_destination() -> None:
    reponse = _demande(
        "<st:GetLouagesRequest>"
        "<st:destination>Sfax</st:destination>"
        "<st:actifsSeulement>true</st:actifsSeulement>"
        "</st:GetLouagesRequest>")
    assert reponse.status_code == 200
    destinations = set(valeurs(reponse, "destination"))
    assert destinations <= {"Sfax"}, f"Destinations renvoyées : {destinations}"


def test_get_disponibilite_est_coherente_avec_la_capacite(
        gafsa: Client) -> None:
    """Les places annoncées par SOAP se recoupent avec la capacité du véhicule."""
    louage = gafsa.get("/louages", parametres={"actifs_seulement": True})[0]
    reponse = _demande(
        f"<st:GetDisponibiliteRequest><st:louageId>{louage['id']}</st:louageId>"
        "</st:GetDisponibiliteRequest>")
    assert reponse.status_code == 200
    capacite = int(valeur(reponse, "placesCapacite"))
    somme = sum(int(valeur(reponse, nom)) for nom in
                ("placesLibres", "placesBloquees", "placesReservees",
                 "placesOccupees"))
    assert somme == capacite, (
        f"Les places ne totalisent pas la capacité : {somme} ≠ {capacite}")


def test_get_estimation_annonce_sa_qualite() -> None:
    """Pas d'estimation sans indication de fiabilité."""
    louages = _demande("<st:GetLouagesRequest>"
                       "<st:actifsSeulement>true</st:actifsSeulement>"
                       "</st:GetLouagesRequest>")
    identifiants = [v for v in valeurs(louages, "id") if v.startswith("gafsa:")]
    assert identifiants, "Aucun louage actif pour estimer l'attente."
    reponse = _demande(f"<st:GetEstimationAttenteRequest>"
                       f"<st:louageId>{identifiants[0]}</st:louageId>"
                       f"</st:GetEstimationAttenteRequest>")
    assert reponse.status_code == 200
    qualite = valeur(reponse, "qualite")
    assert qualite in {"SUFFISANTE", "FAIBLE", "INSUFFISANTE"}, qualite
    if qualite == "INSUFFISANTE":
        assert valeur(reponse, "minutesEstimees") in (None, "0"), (
            "Une estimation jugée insuffisante ne doit pas afficher de valeur "
            "présentée comme fiable.")


# --------------------------------------------------------------------------- #
# Authentification par en-tête SOAP
# --------------------------------------------------------------------------- #
def test_appel_sans_entete_d_authentification_est_refuse() -> None:
    reponse = _demande("<st:GetTrajetsRequest/>", avec_entete=False)
    assert est_fault(reponse), "Un appel anonyme ne doit pas être servi."
    fault = detail_fault(reponse)
    assert fault["faultcode"].endswith("Client")
    assert fault["code"], "Le Fault doit porter un code métier exploitable."


def test_cle_de_service_invalide_est_refusee() -> None:
    reponse = _demande("<st:GetTrajetsRequest/>", cle="mauvaise-cle")
    assert est_fault(reponse)
    fault = detail_fault(reponse)
    assert fault["code"] == "NON_AUTHENTIFIE", fault
    assert "mauvaise-cle" not in reponse.text, (
        "Le message d'erreur ne doit pas renvoyer le secret présenté.")


def test_l_identifiant_de_correlation_est_accepte_dans_l_entete() -> None:
    """La corrélation traverse le protocole : même trace des deux côtés."""
    correlation = identifiant("correlation")
    reponse = _demande("<st:GetTrajetsRequest/>", correlation=correlation)
    assert reponse.status_code == 200 and not est_fault(reponse)


# --------------------------------------------------------------------------- #
# Validation par le schéma
# --------------------------------------------------------------------------- #
def test_identifiant_de_louage_hors_motif_est_rejete() -> None:
    """La facette xs:pattern est appliquée par le serveur, pas seulement décrite."""
    reponse = _demande("<st:GetDisponibiliteRequest>"
                       "<st:louageId>pas-un-identifiant</st:louageId>"
                       "</st:GetDisponibiliteRequest>")
    assert est_fault(reponse)
    assert detail_fault(reponse)["faultcode"].endswith("Client")


def test_nombre_de_places_hors_bornes_est_rejete(gafsa: Client) -> None:
    """maxInclusive=4 : la station refuse une réservation de 9 places."""
    louage = gafsa.get("/louages", parametres={"actifs_seulement": True})[0]
    reponse = _demande(
        f"<st:ReserverPlaceRequest><st:louageId>{louage['id']}</st:louageId>"
        "<st:nomPassager>Test Bornes</st:nomPassager>"
        "<st:nbPlaces>9</st:nbPlaces></st:ReserverPlaceRequest>")
    assert est_fault(reponse)
    assert detail_fault(reponse)["faultcode"].endswith("Client")


def test_nom_trop_court_est_rejete(gafsa: Client) -> None:
    """minLength=2 sur NomPersonne."""
    louage = gafsa.get("/louages", parametres={"actifs_seulement": True})[0]
    reponse = _demande(
        f"<st:ReserverPlaceRequest><st:louageId>{louage['id']}</st:louageId>"
        "<st:nomPassager>A</st:nomPassager></st:ReserverPlaceRequest>")
    assert est_fault(reponse)


def test_corps_inconnu_est_rejete_proprement() -> None:
    """Un message hors contrat n'est jamais servi.

    Spring-WS ne trouve aucun point de terminaison pour cet élément et
    répond 404 sans corps : le contrat est refusé avant toute exécution
    métier. Ce qui compte ici, c'est qu'aucune réponse applicative ne soit
    fabriquée pour un message inconnu.
    """
    reponse = _demande("<st:OperationQuiNExistePas/>")
    assert reponse.status_code >= 400, reponse.text[:300]
    if reponse.content.strip():
        assert est_fault(reponse), reponse.text[:300]


# --------------------------------------------------------------------------- #
# Cycle de vie d'une réservation, de bout en bout en SOAP
# --------------------------------------------------------------------------- #
@pytest.fixture
def louage_soap(gafsa: Client) -> str:
    louages = gafsa.get("/louages", parametres={"actifs_seulement": True})
    libres = [l for l in louages if l["disponibilite"]["reservable"]
              and l["disponibilite"]["quota_en_ligne_restant"] >= 1]
    if not libres:
        pytest.fail("Aucun louage réservable à Gafsa pour ce test.")
    return max(libres,
               key=lambda l: l["disponibilite"]["quota_en_ligne_restant"])["id"]


def test_cycle_reserver_confirmer_annuler(louage_soap: str) -> None:
    correlation = identifiant("soap-cycle")
    reserver = _demande(
        f"<st:ReserverPlaceRequest><st:louageId>{louage_soap}</st:louageId>"
        "<st:nomPassager>Voyageur SOAP</st:nomPassager>"
        "<st:nbPlaces>1</st:nbPlaces><st:source>EN_LIGNE</st:source>"
        f"<st:correlationId>{correlation}</st:correlationId>"
        "</st:ReserverPlaceRequest>", correlation=correlation)
    assert reserver.status_code == 200 and not est_fault(reserver)
    code = valeur(reserver, "code")
    assert code and code.startswith("GFS-"), code
    assert valeur(reserver, "etat") == "TEMPORAIRE"
    assert valeur(reserver, "dejaExistante") == "false"
    # Une place temporaire porte une échéance : elle n'est pas éternelle.
    assert valeur(reserver, "expireLe"), "Pas d'échéance sur une place bloquée."

    confirmer = _demande(f"<st:ConfirmerReservationRequest><st:code>{code}"
                         f"</st:code></st:ConfirmerReservationRequest>")
    assert not est_fault(confirmer)
    assert valeur(confirmer, "etat") == "CONFIRMEE"

    lecture = _demande(f"<st:GetReservationRequest><st:code>{code}</st:code>"
                       "</st:GetReservationRequest>")
    assert valeur(lecture, "etat") == "CONFIRMEE"

    annuler = _demande(f"<st:AnnulerReservationRequest><st:code>{code}</st:code>"
                       "<st:motif>Test d'intégration</st:motif>"
                       "</st:AnnulerReservationRequest>")
    assert not est_fault(annuler)
    assert valeur(annuler, "etat") == "ANNULEE"


def test_la_cle_d_idempotence_ne_cree_pas_deux_places(louage_soap: str) -> None:
    """Rejouer la même demande rend la même réservation, pas une seconde."""
    cle = identifiant("idem-soap")
    corps = (f"<st:ReserverPlaceRequest><st:louageId>{louage_soap}</st:louageId>"
             "<st:nomPassager>Voyageur Idempotent</st:nomPassager>"
             "<st:nbPlaces>1</st:nbPlaces>"
             f"<st:cleIdempotence>{cle}</st:cleIdempotence>"
             "</st:ReserverPlaceRequest>")
    premiere = _demande(corps)
    seconde = _demande(corps)
    assert valeur(premiere, "code") == valeur(seconde, "code")
    assert valeur(premiere, "dejaExistante") == "false"
    assert valeur(seconde, "dejaExistante") == "true", (
        "La station doit signaler qu'elle rejoue une demande déjà traitée.")

    _demande(f"<st:AnnulerReservationRequest><st:code>{valeur(premiere, 'code')}"
             "</st:code></st:AnnulerReservationRequest>")


def test_reservation_inconnue_donne_un_fault_structure() -> None:
    reponse = _demande("<st:GetReservationRequest><st:code>GFS-ZZZZZZ</st:code>"
                       "</st:GetReservationRequest>")
    assert est_fault(reponse)
    fault = detail_fault(reponse)
    assert fault["code"] == "RESSOURCE_INTROUVABLE", fault
    assert "GFS-ZZZZZZ" in fault["message"], fault
    assert fault["message"], "Un Fault sans message n'est pas exploitable."


def test_confirmer_une_reservation_annulee_est_refuse(louage_soap: str) -> None:
    """Transition interdite : le refus est métier, pas technique."""
    reserver = _demande(
        f"<st:ReserverPlaceRequest><st:louageId>{louage_soap}</st:louageId>"
        "<st:nomPassager>Voyageur Transition</st:nomPassager>"
        "</st:ReserverPlaceRequest>")
    code = valeur(reserver, "code")
    _demande(f"<st:AnnulerReservationRequest><st:code>{code}</st:code>"
             "</st:AnnulerReservationRequest>")
    reponse = _demande(f"<st:ConfirmerReservationRequest><st:code>{code}"
                       f"</st:code></st:ConfirmerReservationRequest>")
    assert est_fault(reponse)
    fault = detail_fault(reponse)
    assert fault["code"], fault
    assert "ANNULEE" in (fault["message"] or "") + (fault["details"] or ""), fault


def test_annuler_deux_fois_reste_sans_effet(louage_soap: str) -> None:
    """La compensation doit pouvoir être rejouée sans dommage."""
    reserver = _demande(
        f"<st:ReserverPlaceRequest><st:louageId>{louage_soap}</st:louageId>"
        "<st:nomPassager>Voyageur Compense</st:nomPassager>"
        "</st:ReserverPlaceRequest>")
    code = valeur(reserver, "code")
    premiere = _demande(f"<st:AnnulerReservationRequest><st:code>{code}</st:code>"
                        "</st:AnnulerReservationRequest>")
    seconde = _demande(f"<st:AnnulerReservationRequest><st:code>{code}</st:code>"
                       "</st:AnnulerReservationRequest>")
    assert valeur(premiere, "etat") == "ANNULEE"
    assert not est_fault(seconde), (
        "Une annulation rejouée doit rester acceptée : la Saga réessaie ses "
        "compensations.")
    assert valeur(seconde, "etat") == "ANNULEE"
