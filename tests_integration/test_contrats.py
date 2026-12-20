# -*- coding: utf-8 -*-
"""Contrats publiés : WSDL, XSD et OpenAPI, tels qu'ils sont servis.

Un service orienté contrat se juge d'abord sur son contrat : il doit être
téléchargeable, valide, et consommable par un outil tiers qui ne connaît que
lui. Ces tests téléchargent les documents depuis les services en marche —
pas depuis les fichiers du dépôt — et les font analyser par lxml puis par
Zeep, un client SOAP qui ne sait rien de l'implémentation Java.
"""
from __future__ import annotations

import httpx
import pytest
from lxml import etree

from tests_integration.outils import ADRESSES, Client

NS_WSDL = "http://schemas.xmlsoap.org/wsdl/"
NS_SOAP11 = "http://schemas.xmlsoap.org/wsdl/soap/"
NS_SOAP12 = "http://schemas.xmlsoap.org/wsdl/soap12/"
NS_XSD = "http://www.w3.org/2001/XMLSchema"
NS_STATION = "http://louageconnect.tn/station/gafsa"


# --------------------------------------------------------------------------- #
# Station de Gafsa : WSDL et XSD
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def wsdl() -> etree._Element:
    reponse = httpx.get(ADRESSES.wsdl_gafsa, timeout=10.0)
    assert reponse.status_code == 200, "Le WSDL doit être servi par la station."
    assert "xml" in reponse.headers.get("content-type", "")
    return etree.fromstring(reponse.content)


@pytest.fixture(scope="module")
def xsd_brut() -> bytes:
    reponse = httpx.get(ADRESSES.xsd_gafsa, timeout=10.0)
    assert reponse.status_code == 200, "Le XSD doit être servi par la station."
    return reponse.content


def test_wsdl_declare_le_bon_espace_de_noms(wsdl: etree._Element) -> None:
    assert wsdl.get("targetNamespace") == NS_STATION


def test_wsdl_publie_les_operations_metier(wsdl: etree._Element) -> None:
    """Le contrat annonce les opérations dont la plateforme a besoin."""
    operations = {e.get("name") for e in
                  wsdl.iter(f"{{{NS_WSDL}}}operation")}
    attendues = {"GetTrajets", "GetLouages", "GetDisponibilite", "GetTarif",
                 "GetEstimationAttente", "ReserverPlace", "ConfirmerReservation",
                 "AnnulerReservation", "GetReservation", "CheckInPassager"}
    manquantes = attendues - operations
    assert not manquantes, f"Opérations absentes du WSDL : {sorted(manquantes)}"


def test_wsdl_ne_publie_que_la_liaison_reellement_servie(
        wsdl: etree._Element) -> None:
    """Une seule liaison déclarée : SOAP 1.1, et elle fonctionne.

    La pile SAAJ de la station est instanciée pour une seule version du
    protocole. Annoncer en plus une liaison SOAP 1.2 donnerait un contrat
    plus riche mais mensonger : un client qui la choisirait recevrait une
    erreur interne. Le contrat ne promet donc que ce qui est tenu.
    """
    liaisons11 = list(wsdl.iter(f"{{{NS_SOAP11}}}binding"))
    liaisons12 = list(wsdl.iter(f"{{{NS_SOAP12}}}binding"))
    assert liaisons11, "Liaison SOAP 1.1 absente du WSDL."
    assert not liaisons12, (
        "Une liaison SOAP 1.2 est annoncée alors que la station ne sait pas "
        "y répondre : le contrat promettrait plus qu'il ne tient.")


def test_wsdl_expose_le_port_utilise_par_la_plateforme(wsdl: etree._Element) -> None:
    """Le port nommé dans le catalogue existe bien dans le contrat."""
    ports = {e.get("name") for e in wsdl.iter(f"{{{NS_WSDL}}}port")}
    assert "StationGafsaPortSoap11" in ports, f"Ports publiés : {sorted(ports)}"


def test_xsd_est_un_schema_compilable(xsd_brut: bytes) -> None:
    """Le schéma doit être compilable, pas seulement bien formé."""
    schema = etree.XMLSchema(etree.fromstring(xsd_brut))
    assert schema is not None


def test_xsd_contraint_reellement_les_donnees(xsd_brut: bytes) -> None:
    """Des facettes, pas seulement des xs:string : le contrat valide côté serveur."""
    racine = etree.fromstring(xsd_brut)
    patterns = [e.get("value") for e in racine.iter(f"{{{NS_XSD}}}pattern")]
    bornes = [e.get("value") for e in racine.iter(f"{{{NS_XSD}}}maxInclusive")]
    longueurs = [e.get("value") for e in racine.iter(f"{{{NS_XSD}}}maxLength")]
    enumerations = [e.get("value") for e in racine.iter(f"{{{NS_XSD}}}enumeration")]
    assert "GFS-[A-Z0-9]{6}" in patterns, "Le code de réservation n'est pas contraint."
    assert "4" in bornes, "Le nombre de places n'est pas borné."
    assert longueurs, "Aucune longueur maximale : les chaînes ne sont pas contraintes."
    assert "EN_REMPLISSAGE" in enumerations


def test_xsd_valide_une_requete_conforme_et_refuse_une_requete_fautive(
        xsd_brut: bytes) -> None:
    """Le schéma distingue effectivement une demande valide d'une invalide."""
    schema = etree.XMLSchema(etree.fromstring(xsd_brut))
    conforme = etree.fromstring(f"""
        <st:ReserverPlaceRequest xmlns:st="{NS_STATION}">
          <st:louageId>gafsa:1</st:louageId>
          <st:nomPassager>Nadia Khalil</st:nomPassager>
          <st:nbPlaces>2</st:nbPlaces>
        </st:ReserverPlaceRequest>""".encode("utf-8"))
    assert schema.validate(conforme), schema.error_log

    trop_de_places = etree.fromstring(f"""
        <st:ReserverPlaceRequest xmlns:st="{NS_STATION}">
          <st:louageId>gafsa:1</st:louageId>
          <st:nomPassager>Nadia Khalil</st:nomPassager>
          <st:nbPlaces>9</st:nbPlaces>
        </st:ReserverPlaceRequest>""".encode("utf-8"))
    assert not schema.validate(trop_de_places), (
        "nbPlaces=9 devrait violer la facette maxInclusive=4.")


def test_wsdl_consommable_par_un_client_soap_tiers() -> None:
    """Zeep construit son client à partir du seul WSDL publié.

    C'est la preuve d'un contrat exploitable : un outil qui ne connaît ni le
    code Java ni la base de la station sait appeler le service.
    """
    zeep = pytest.importorskip("zeep")
    client = zeep.Client(wsdl=ADRESSES.wsdl_gafsa)
    service = client.bind("StationGafsaService", "StationGafsaPortSoap11")
    assert hasattr(service, "GetTrajets")
    assert hasattr(service, "ReserverPlace")


# --------------------------------------------------------------------------- #
# Station de Sfax : OpenAPI
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def openapi_sfax() -> dict:
    reponse = httpx.get(f"{ADRESSES.sfax}/openapi.json", timeout=10.0)
    assert reponse.status_code == 200
    return reponse.json()


def test_openapi_sfax_est_une_description_v3(openapi_sfax: dict) -> None:
    assert openapi_sfax["openapi"].startswith("3.")
    assert openapi_sfax["info"]["title"]


def test_openapi_sfax_decrit_les_operations_de_reservation(openapi_sfax: dict) -> None:
    chemins = openapi_sfax["paths"]
    for chemin, verbe in (("/reservations", "post"),
                          ("/reservations/{code}", "get"),
                          ("/reservations/{code}", "patch"),
                          ("/reservations/{code}", "delete"),
                          ("/louages", "get"),
                          ("/louages/{louage_id}/disponibilite", "get"),
                          ("/trajets", "get")):
        assert chemin in chemins, f"Chemin absent de l'OpenAPI : {chemin}"
        assert verbe in chemins[chemin], f"{verbe.upper()} {chemin} non décrit."


def test_openapi_sfax_documente_les_codes_d_erreur(openapi_sfax: dict) -> None:
    """Les réponses d'échec font partie du contrat, pas seulement le succès."""
    reservation = openapi_sfax["paths"]["/reservations"]["post"]["responses"]
    assert "201" in reservation
    assert any(code in reservation for code in ("409", "404", "422")), (
        f"Aucun code d'échec documenté : {sorted(reservation)}")


def test_openapi_sfax_declare_l_entete_d_idempotence(openapi_sfax: dict) -> None:
    parametres = openapi_sfax["paths"]["/reservations"]["post"].get("parameters", [])
    noms = {p.get("name") for p in parametres}
    assert "Idempotency-Key" in noms, f"En-têtes décrits : {sorted(noms)}"


# --------------------------------------------------------------------------- #
# Plateforme : contrat REST et cohérence avec le catalogue
# --------------------------------------------------------------------------- #
def test_openapi_plateforme_decrit_les_operations_du_voyageur(
        plateforme: Client) -> None:
    document = plateforme.get("/openapi.json")
    chemins = document["paths"]
    for chemin in ("/recherche", "/reservations", "/voyages/{workflow_id}",
                   "/destinations", "/notifications"):
        assert chemin in chemins, f"Chemin absent : {chemin}"


def test_la_plateforme_annonce_les_memes_stations_que_son_catalogue(
        plateforme: Client) -> None:
    """Le catalogue statique est la seule source d'adressage : pas d'annuaire."""
    sante = plateforme.get("/sante")
    assert sante["catalogue"]["annuaire_dynamique"] is False
    assert set(sante["stations"]) == {"gafsa", "sfax"}
    assert sante["stations"]["gafsa"]["protocole"] == "SOAP"
    assert sante["stations"]["sfax"]["protocole"] == "REST"


def test_les_contrats_annonces_sont_joignables(plateforme: Client) -> None:
    """Chaque adresse de contrat publiée par la plateforme répond vraiment."""
    contrats = plateforme.get("/supervision/contrats")["contrats"]
    assert len(contrats) == 2, "Les deux contrats doivent être supervisés."
    for entree in contrats:
        assert entree["publie"] is True, (
            f"Contrat non publié par {entree['station_id']}.")
        assert entree["taille_octets"] > 0
        reponse = httpx.get(entree["adresse_contrat"], timeout=10.0)
        assert reponse.status_code == 200, (
            f"Contrat injoignable : {entree['adresse_contrat']}")
        if entree.get("adresse_schema"):
            assert httpx.get(entree["adresse_schema"],
                             timeout=10.0).status_code == 200


def test_les_versions_de_contrat_concordent(plateforme: Client) -> None:
    """La plateforme compare la version annoncée à celle qu'elle attend."""
    attendues = {s["id"]: s["version_contrat_attendue"]
                 for s in plateforme.get("/supervision/integration")["stations"]}
    etat = plateforme.get("/supervision/stations")
    assert etat["stations_joignables"] == etat["stations_declarees"]
    for station in etat["stations"]:
        assert station["contrat_compatible"] is True, (
            f"Version incompatible pour {station['station_id']} : annoncée "
            f"{station['version_contrat']}, attendue "
            f"{attendues.get(station['station_id'])}")


# --------------------------------------------------------------------------- #
# Cloisonnement des identités entre stations
# --------------------------------------------------------------------------- #
# Les deux stations sont des applications autonomes : chacune authentifie ses
# propres agents avec son propre secret. Un jeton émis par l'une ne doit donc
# rien ouvrir chez l'autre, ni en lecture ni en écriture. C'est l'exigence
# « les agents d'une station ne doivent pas pouvoir modifier les données d'une
# autre station sans autorisation », éprouvée sur les services en marche.
def test_un_jeton_d_agent_de_sfax_n_ouvre_rien_a_gafsa(
        gafsa: Client, sfax: Client) -> None:
    for methode, chemin in (("GET", "/moi"),
                            ("GET", "/louages"),
                            ("POST", "/louages/gafsa:1/depart")):
        reponse = gafsa.brut(methode, chemin, corps={} if methode == "POST" else None,
                             jeton=sfax.jeton, sans_authentification=True)
        assert reponse.status_code == 401, (
            f"{methode} {chemin} a répondu {reponse.status_code} à un jeton "
            f"émis par la station de Sfax : les identités doivent rester "
            f"cloisonnées.")


def test_un_jeton_d_agent_de_gafsa_n_ouvre_rien_a_sfax(
        gafsa: Client, sfax: Client) -> None:
    for methode, chemin in (("GET", "/auth/moi"),
                            ("GET", "/louages"),
                            ("POST", "/louages/sfax:1/depart")):
        reponse = sfax.brut(methode, chemin, corps={} if methode == "POST" else None,
                            jeton=gafsa.jeton, sans_authentification=True)
        assert reponse.status_code == 401, (
            f"{methode} {chemin} a répondu {reponse.status_code} à un jeton "
            f"émis par la station de Gafsa : les identités doivent rester "
            f"cloisonnées.")


def test_la_cle_de_service_d_une_station_ne_vaut_pas_pour_l_autre(
        gafsa: Client, sfax: Client) -> None:
    """La clé que la plateforme présente à Sfax n'a pas cours à Gafsa."""
    reponse = gafsa.brut("GET", "/louages", cle_api=ADRESSES.cle_service_sfax,
                         sans_authentification=True)
    assert reponse.status_code == 401, (
        "La clé de service de Sfax ne doit pas authentifier un appel à Gafsa.")
