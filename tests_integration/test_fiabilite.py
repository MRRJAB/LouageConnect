# -*- coding: utf-8 -*-
"""Fiabilité : ce qui se passe quand le réseau trahit.

Une station qui ne répond plus, une réponse qui met trop longtemps, une
réponse illisible, une réponse perdue après coup, une compensation
impossible, la plateforme qui redémarre au milieu d'un voyage. Aucun de ces
cas n'est simulé par une réponse fabriquée : une **vraie** station est
placée derrière un intermédiaire qui coupe, retarde ou abîme la connexion
(voir :mod:`tests_integration.pannes`).

Pour ne pas abîmer la plateforme de développement, ces tests démarrent leur
propre instance de la plateforme, sur un autre port, avec sa propre base et
un catalogue qui pointe vers les intermédiaires.
"""
from __future__ import annotations

import copy
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Iterator

import httpx
import pytest
import yaml

from tests_integration import pannes
from tests_integration.outils import ADRESSES, Client, attendre, identifiant

RACINE = Path(__file__).resolve().parents[1]
PLATEFORME = RACINE / "louage-connect"
CATALOGUE_SOURCE = PLATEFORME / "config" / "stations.yaml"

pytestmark = [pytest.mark.panne, pytest.mark.lent]


# --------------------------------------------------------------------------- #
# Une plateforme à nous, derrière les intermédiaires
# --------------------------------------------------------------------------- #
class PlateformeDeTest:
    """Une instance de la plateforme lancée pour la durée du module."""

    def __init__(self, dossier: Path, catalogue: Path, port: int) -> None:
        self.dossier = dossier
        self.catalogue = catalogue
        self.port = port
        self.processus: subprocess.Popen | None = None
        self.sorties = dossier / "plateforme.log"

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def environnement(self) -> dict[str, str]:
        env = dict(os.environ)
        env.update({
            "LC_CATALOGUE": str(self.catalogue),
            "LC_BASE": str(self.dossier / "plateforme-test.db"),
            "LC_PORT": str(self.port),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
        })
        return env

    def demarrer(self) -> None:
        python = PLATEFORME / ".venv" / "Scripts" / "python.exe"
        if not python.exists():                      # postes non Windows
            python = PLATEFORME / ".venv" / "bin" / "python"
        journal = self.sorties.open("ab")
        self.processus = subprocess.Popen(
            [str(python), "-m", "uvicorn", "app.main:app",
             "--host", "127.0.0.1", "--port", str(self.port),
             "--log-level", "warning"],
            cwd=str(PLATEFORME), env=self.environnement(),
            stdout=journal, stderr=journal,
            creationflags=(subprocess.CREATE_NEW_PROCESS_GROUP
                           if os.name == "nt" else 0))
        self.attendre_demarrage()

    def attendre_demarrage(self, delai_s: float = 45.0) -> None:
        limite = time.monotonic() + delai_s
        while time.monotonic() < limite:
            if self.processus and self.processus.poll() is not None:
                raise AssertionError(
                    "La plateforme de test s'est arrêtée au démarrage :\n"
                    + self.sorties.read_text(encoding="utf-8",
                                             errors="replace")[-2000:])
            try:
                if httpx.get(f"{self.url}/sante", timeout=2.0).status_code == 200:
                    return
            except httpx.HTTPError:
                time.sleep(0.4)
        raise AssertionError(f"La plateforme de test n'a pas démarré sur "
                             f"{self.url}")

    def tuer(self) -> None:
        """Arrêt brutal : c'est ce qu'on veut éprouver, pas un arrêt propre."""
        if self.processus and self.processus.poll() is None:
            self.processus.kill()
            self.processus.wait(timeout=15)

    def arreter(self) -> None:
        if self.processus and self.processus.poll() is None:
            if os.name == "nt":
                self.processus.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                self.processus.terminate()
            try:
                self.processus.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.processus.kill()


def _catalogue_derive(destination: Path, adresses: dict[str, str]) -> Path:
    """Copie du catalogue dont les adresses pointent vers les intermédiaires."""
    catalogue = yaml.safe_load(CATALOGUE_SOURCE.read_text(encoding="utf-8"))
    for station in catalogue["stations"]:
        remplacement = adresses[station["id"]]
        origine = station["base_url"].rstrip("/")
        for cle in ("base_url", "adresse_service", "adresse_contrat",
                    "adresse_schema", "adresse_documentation"):
            valeur = station.get(cle)
            if isinstance(valeur, str):
                station[cle] = valeur.replace(origine, remplacement)
    destination.write_text(yaml.safe_dump(catalogue, allow_unicode=True,
                                          sort_keys=False), encoding="utf-8")
    return destination


@pytest.fixture(scope="module")
def banc(gafsa: Client, sfax: Client) -> Iterator[dict[str, Any]]:
    """Deux intermédiaires et une plateforme qui ne parle qu'à travers eux."""
    dossier = Path(tempfile.mkdtemp(prefix="louageconnect-pannes-"))
    proxy_gafsa = pannes.ProxyPanne(ADRESSES.gafsa).demarrer()
    proxy_sfax = pannes.ProxyPanne(ADRESSES.sfax).demarrer()
    catalogue = _catalogue_derive(
        dossier / "stations-pannes.yaml",
        {"gafsa": proxy_gafsa.adresse, "sfax": proxy_sfax.adresse})
    plateforme = PlateformeDeTest(dossier, catalogue, pannes.port_libre())
    plateforme.demarrer()

    # Délai généreux : certains tests mesurent l'abandon de la plateforme
    # elle-même, qui peut réessayer plusieurs fois avant de renoncer.
    client = Client(plateforme.url, delai=120.0)
    administration = Client(plateforme.url, delai=120.0)
    administration.cle_api = ADRESSES.cle_admin_plateforme
    # Premier contact en mode normal : le WSDL et l'OpenAPI sont chargés.
    client.post("/recherche", {"ville_depart": "Gafsa",
                               "ville_arrivee": "Sfax", "nb_places": 1})
    try:
        yield {"plateforme": plateforme, "client": client,
               "administration": administration,
               "gafsa": proxy_gafsa, "sfax": proxy_sfax,
               "station_gafsa": gafsa, "station_sfax": sfax}
    finally:
        client.fermer()
        administration.fermer()
        plateforme.arreter()
        proxy_gafsa.arreter()
        proxy_sfax.arreter()
        shutil.rmtree(dossier, ignore_errors=True)


@pytest.fixture(autouse=True)
def reseau_sain(banc: dict[str, Any]) -> Iterator[None]:
    """Le réseau est rétabli après chaque test, quoi qu'il arrive."""
    yield
    banc["gafsa"].normal()
    banc["sfax"].normal()
    # Le disjoncteur de la plateforme doit se refermer avant le test suivant.
    attendre(lambda: all(
        s["joignable"] for s in
        banc["client"].get("/supervision/stations")["stations"]),
        delai_s=40.0, pas_s=1.0,
        message="les stations ne redeviennent pas joignables")


def etat_station(client: Client, station_id: str) -> dict[str, Any]:
    etat = client.get("/supervision/stations")["stations"]
    return next(s for s in etat if s["station_id"] == station_id)


# --------------------------------------------------------------------------- #
# Station injoignable
# --------------------------------------------------------------------------- #
def test_une_station_injoignable_n_entraine_pas_l_autre(
        banc: dict[str, Any]) -> None:
    """Dégradation partielle : ce qui reste joignable continue de servir."""
    client: Client = banc["client"]
    banc["gafsa"].regler(pannes.COUPURE)

    etat = etat_station(client, "gafsa")
    assert etat["joignable"] is False
    assert etat["statut"] != "OK"
    assert etat["erreur"], "Une station en panne doit être décrite comme telle."
    assert etat_station(client, "sfax")["joignable"] is True

    # La station encore debout continue de servir ses propres liaisons.
    resultat = client.post("/recherche", {"ville_depart": "Sfax",
                                          "ville_arrivee": "Tunis",
                                          "nb_places": 1, "rafraichir": True})
    assert resultat["itineraires"], resultat["diagnostic"]
    assert all(i["stations"] == ["sfax"] for i in resultat["itineraires"]), (
        "Un itinéraire s'appuie sur une station qui ne répond plus.")

    # Et la panne est dite, pas passée sous silence : le réseau publié
    # nomme la station manquante et la cause.
    reseau = client.get("/reseau", parametres={"rafraichir": True})
    assert "gafsa" in reseau["stations_en_echec"], reseau["stations_en_echec"]
    assert reseau["stations_en_echec"]["gafsa"]


def test_une_recherche_qui_depend_de_la_station_en_panne_le_dit(
        banc: dict[str, Any]) -> None:
    client: Client = banc["client"]
    banc["gafsa"].regler(pannes.COUPURE)
    reponse = client.brut("POST", "/recherche", corps={
        "ville_depart": "Gafsa", "ville_arrivee": "Sfax",
        "nb_places": 1, "rafraichir": True})
    if reponse.status_code == 200:
        resultat = reponse.json()
        assert not resultat["itineraires"] or \
            resultat.get("stations_en_echec"), (
            "Des itinéraires sont proposés alors que leur station est muette.")
        assert "gafsa" in str(resultat), resultat
    else:
        assert reponse.status_code in (404, 503), reponse.text
        assert "gafsa" in reponse.text


def test_la_reservation_echoue_franchement_quand_la_station_est_muette(
        banc: dict[str, Any]) -> None:
    """Pas de place promise par une station qui ne répond pas."""
    client: Client = banc["client"]
    resultat = client.post("/recherche", {"ville_depart": "Gafsa",
                                          "ville_arrivee": "Sfax",
                                          "nb_places": 1, "rafraichir": True})
    reservables = [i for i in resultat["itineraires"]
                   if i["reservable_integralement"]]
    assert reservables, resultat["diagnostic"]["message"]

    voyageur = client.post("/inscription", {
        "identifiant": identifiant("panne"), "nom_complet": "Voyageur Panne",
        "mot_de_passe": "mot-de-passe-de-test-2026"})
    banc["gafsa"].regler(pannes.COUPURE)

    reponse = client.brut("POST", "/reservations", corps={
        "itineraire": reservables[0], "nom_passager": "Voyageur Panne",
        "nb_places": 1, "confirmer": True},
        jeton=voyageur["access_token"],
        entetes={"Idempotency-Key": identifiant("panne")})
    assert reponse.status_code == 409, reponse.text
    voyage = reponse.json()
    assert voyage["etat"] in ("ECHEC", "ECHEC_COMPENSE"), voyage["etat"]
    assert voyage["echec"]["code"], voyage["echec"]
    assert voyage["resultat"]["reservations"] == [], (
        "Aucune place ne doit être annoncée comme obtenue.")


# --------------------------------------------------------------------------- #
# Délais et réponses illisibles
# --------------------------------------------------------------------------- #
def test_un_delai_depasse_est_abandonne_et_signale(banc: dict[str, Any]) -> None:
    """La plateforme n'attend pas indéfiniment une station lente."""
    client: Client = banc["client"]
    integration = client.get("/supervision/integration")["stations"]
    politique = next(s for s in integration
                     if s["id"] == "sfax")["politique"]
    banc["sfax"].regler(pannes.LENTEUR, delai_s=politique["delai_lecture_s"] + 5)

    depart = time.monotonic()
    etat = etat_station(client, "sfax")
    duree = time.monotonic() - depart

    assert etat["joignable"] is False
    assert etat["cause"] == "DELAI_DEPASSE", etat
    plafond = politique["delai_total_s"] * politique["tentatives_max"] + 15
    assert duree < plafond, (
        f"La plateforme a attendu {duree:.1f} s, au-delà de sa propre "
        f"politique ({plafond:.1f} s).")


def test_une_reponse_illisible_est_refusee_sans_etre_interpretee(
        banc: dict[str, Any]) -> None:
    client: Client = banc["client"]
    banc["sfax"].regler(pannes.CORRUPTION)
    etat = etat_station(client, "sfax")
    assert etat["joignable"] is False
    assert etat["cause"] == "REPONSE_INVALIDE", etat
    assert etat["erreur"], "Une réponse illisible doit être expliquée."


def test_le_disjoncteur_s_ouvre_puis_se_referme(banc: dict[str, Any]) -> None:
    """Après des échecs répétés, la plateforme cesse d'insister."""
    client: Client = banc["client"]
    integration = client.get("/supervision/integration")["stations"]
    politique = next(s for s in integration if s["id"] == "gafsa")["politique"]
    banc["gafsa"].regler(pannes.COUPURE)

    for _ in range(politique["seuil_disjoncteur"] + 2):
        etat_station(client, "gafsa")

    etat = etat_station(client, "gafsa")
    assert etat["disjoncteur"]["etat"] == "OUVERT", etat["disjoncteur"]

    # Disjoncteur ouvert : l'échec est immédiat, la station n'est plus appelée.
    banc["gafsa"].oublier()
    depart = time.monotonic()
    etat_station(client, "gafsa")
    assert time.monotonic() - depart < 2.0, (
        "Le disjoncteur ouvert doit faire échouer tout de suite.")
    assert banc["gafsa"].nb_appels() == 0, (
        "La plateforme continue d'appeler une station dont le disjoncteur "
        "est ouvert.")


# --------------------------------------------------------------------------- #
# Réponse perdue
# --------------------------------------------------------------------------- #
def test_une_reponse_perdue_ne_fait_pas_deux_places(
        banc: dict[str, Any]) -> None:
    """Le cas le plus traître : l'effet a eu lieu, la réponse s'est perdue.

    La station crée bien la réservation, mais la plateforme ne reçoit rien.
    Elle réessaie avec la **même clé d'idempotence** : la station reconnaît
    la demande et renvoie la réservation existante, au lieu d'en créer une
    seconde.
    """
    client: Client = banc["client"]
    station_sfax: Client = banc["station_sfax"]
    resultat = client.post("/recherche", {"ville_depart": "Sfax",
                                          "ville_arrivee": "Tunis",
                                          "nb_places": 1, "rafraichir": True})
    reservables = [i for i in resultat["itineraires"]
                   if i["reservable_integralement"]]
    assert reservables, resultat["diagnostic"]["message"]
    itineraire = reservables[0]
    louage_id = itineraire["segments"][0]["louage_id"]
    avant = station_sfax.get(f"/louages/{louage_id}/disponibilite")

    voyageur = client.post("/inscription", {
        "identifiant": identifiant("perdue"), "nom_complet": "Voyageur Perdu",
        "mot_de_passe": "mot-de-passe-de-test-2026"})
    banc["sfax"].oublier()
    # Seule la réponse de la réservation se perd ; les lectures qui la
    # précèdent et la reprise qui la suit passent normalement.
    banc["sfax"].regler(pannes.REPONSE_PERDUE, nb_appels=1,
                        chemin="/reservations", methodes=("POST",))

    workflow = client.post("/reservations", {
        "itineraire": itineraire, "nom_passager": "Voyageur Perdu",
        "nb_places": 1, "confirmer": False},
        jeton=voyageur["access_token"],
        entetes={"Idempotency-Key": identifiant("perdue")})

    assert workflow["etat"] == "PLACES_BLOQUEES", workflow.get("echec")
    reservations = workflow["resultat"]["reservations"]
    assert len(reservations) == 1

    apres = station_sfax.get(f"/louages/{louage_id}/disponibilite")
    assert apres["places_libres"] == avant["places_libres"] - 1, (
        "La réponse perdue a fait consommer deux places au lieu d'une.")

    # Preuve sur le fil : la station a bien reçu deux demandes de
    # réservation — celle dont la réponse s'est perdue, puis la reprise.
    envois = banc["sfax"].nb_appels("/reservations")
    assert envois >= 2, (
        f"Une seule demande de réservation a atteint la station : la reprise "
        f"après réponse perdue n'a pas eu lieu "
        f"({banc['sfax'].appels[-6:]}).")

    client.delete(f"/voyages/{workflow['id']}",
                  parametres={"motif": "Fin du test"},
                  jeton=voyageur["access_token"])


# --------------------------------------------------------------------------- #
# Compensation impossible, puis rejouée
# --------------------------------------------------------------------------- #
def test_une_compensation_impossible_est_rejouee_plus_tard(
        banc: dict[str, Any]) -> None:
    """La place ne peut pas être rendue tout de suite : elle le sera.

    Le second segment échoue, et la station du premier devient muette juste
    avant la compensation. La plateforme l'enregistre comme impossible, le
    dit, et rejoue la compensation quand la station revient.
    """
    client: Client = banc["client"]
    station_gafsa: Client = banc["station_gafsa"]
    administration: Client = banc["administration"]

    resultat = client.post("/recherche", {"ville_depart": "Gafsa",
                                          "ville_arrivee": "Gabès",
                                          "nb_places": 1, "rafraichir": True,
                                          "inclure_non_garantis": True})
    reservables = [i for i in resultat["itineraires"]
                   if i["reservable_integralement"]]
    if not reservables:
        pytest.skip("Aucun itinéraire Gafsa → Gabès réservable actuellement : "
                    f"{resultat['diagnostic']['message']}")
    itineraire = copy.deepcopy(reservables[0])
    louage_gafsa = itineraire["segments"][0]["louage_id"]
    avant = station_gafsa.get(f"/louages/{louage_gafsa}/disponibilite")
    itineraire["segments"][1]["louage_id"] = "sfax:999999"   # second segment voué à l'échec

    voyageur = client.post("/inscription", {
        "identifiant": identifiant("compensation"),
        "nom_complet": "Voyageur Compensation",
        "mot_de_passe": "mot-de-passe-de-test-2026"})
    # Le premier appel SOAP (la réservation) passe ; tout le reste est coupé,
    # y compris l'annulation qui devrait suivre.
    banc["gafsa"].regler(pannes.COUPURE, apres=1)

    reponse = client.brut("POST", "/reservations", corps={
        "itineraire": itineraire, "nom_passager": "Voyageur Compensation",
        "nb_places": 1, "confirmer": True},
        jeton=voyageur["access_token"],
        entetes={"Idempotency-Key": identifiant("compensation")})
    assert reponse.status_code == 409, reponse.text
    voyage = reponse.json()
    assert voyage["etat"] in ("ECHEC_PARTIEL", "ECHEC_COMPENSE"), voyage["etat"]

    if voyage["compensation_etat"] == "REUSSIE":
        pytest.skip("La station est restée joignable : la compensation a "
                    "abouti du premier coup, le cas visé ne s'est pas "
                    "produit.")

    assert voyage["compensation_etat"] in ("IMPOSSIBLE", "PARTIELLE"), voyage
    pendante = station_gafsa.get(f"/louages/{louage_gafsa}/disponibilite")
    assert pendante["places_libres"] == avant["places_libres"] - 1, (
        "La place est bien restée bloquée chez la station.")

    # Le réseau revient : la compensation différée doit aboutir.
    banc["gafsa"].normal()
    attendre(lambda: etat_station(client, "gafsa")["joignable"],
             delai_s=40.0, pas_s=1.0,
             message="la station de Gafsa ne redevient pas joignable")
    rejoue = administration.post("/admin/rejouer-compensations")
    assert rejoue["workflows_traites"] >= 1, rejoue

    detail = client.get(f"/supervision/workflows/{voyage['id']}")
    assert detail["compensation_etat"] == "REUSSIE", detail["compensation_etat"]
    assert detail["etat"] == "ECHEC_COMPENSE", detail["etat"]
    rendu = station_gafsa.get(f"/louages/{louage_gafsa}/disponibilite")
    assert rendu["places_libres"] == avant["places_libres"], (
        "La place n'a pas été rendue après le rétablissement.")


# --------------------------------------------------------------------------- #
# Redémarrage de la plateforme au milieu d'un voyage
# --------------------------------------------------------------------------- #
def test_un_redemarrage_ne_laisse_pas_un_voyage_en_suspens(
        banc: dict[str, Any]) -> None:
    """La plateforme est tuée pendant une réservation, puis redémarrée.

    Au démarrage, elle relit ses workflows inachevés et les conclut :
    terminés ou compensés, jamais laissés « en cours » avec des places
    bloquées chez les stations.
    """
    plateforme: PlateformeDeTest = banc["plateforme"]
    client: Client = banc["client"]
    station_sfax: Client = banc["station_sfax"]

    resultat = client.post("/recherche", {"ville_depart": "Sfax",
                                          "ville_arrivee": "Tunis",
                                          "nb_places": 1, "rafraichir": True})
    reservables = [i for i in resultat["itineraires"]
                   if i["reservable_integralement"]]
    assert reservables, resultat["diagnostic"]["message"]
    itineraire = reservables[0]
    louage_id = itineraire["segments"][0]["louage_id"]
    avant = station_sfax.get(f"/louages/{louage_id}/disponibilite")

    voyageur = client.post("/inscription", {
        "identifiant": identifiant("redemarrage"),
        "nom_complet": "Voyageur Interrompu",
        "mot_de_passe": "mot-de-passe-de-test-2026"})
    cle = identifiant("redemarrage")

    # La confirmation reste suspendue : la réservation est faite, le voyage
    # n'est pas conclu quand la plateforme meurt.
    banc["sfax"].regler(pannes.LENTEUR, delai_s=120.0, apres=1)

    def demander() -> None:
        appelant = Client(plateforme.url, delai=5.0)
        try:
            appelant.brut("POST", "/reservations", corps={
                "itineraire": itineraire, "nom_passager": "Voyageur Interrompu",
                "nb_places": 1, "confirmer": True},
                jeton=voyageur["access_token"],
                entetes={"Idempotency-Key": cle})
        except httpx.HTTPError:
            pass          # la plateforme est tuée pendant l'appel : attendu
        finally:
            appelant.fermer()

    fil = threading.Thread(target=demander, daemon=True)
    fil.start()
    # On laisse la réservation aboutir chez la station, puis on tue.
    attendre(lambda: station_sfax.get(
        f"/louages/{louage_id}/disponibilite")["places_libres"]
        < avant["places_libres"],
        delai_s=20.0, message="la place n'a pas été bloquée avant l'arrêt")
    plateforme.tuer()
    fil.join(timeout=10)

    banc["sfax"].normal()
    plateforme.demarrer()

    detail = attendre(
        lambda: _voyage_termine(client, cle),
        delai_s=60.0, pas_s=1.0,
        message="le voyage est resté inachevé après le redémarrage")
    assert detail["termine"] is True, detail["etat"]
    assert detail["etat"] in ("CONFIRME", "ECHEC_COMPENSE", "ECHEC_PARTIEL",
                              "EXPIRE", "ANNULE"), detail["etat"]

    if detail["etat"] == "CONFIRME":
        # Reprise par l'avant : la place est confirmée, le voyageur l'a.
        codes = [r["code"] for r in detail["resultat"]["reservations"]]
        assert codes
        assert station_sfax.get(f"/reservations/{codes[0]}")["etat"] \
            in ("CONFIRMEE", "TEMPORAIRE")
        client.delete(f"/voyages/{detail['id']}",
                      parametres={"motif": "Fin du test"},
                      jeton=voyageur["access_token"])
    else:
        # Reprise par l'arrière : les places sont rendues.
        attendre(lambda: station_sfax.get(
            f"/louages/{louage_id}/disponibilite")["places_libres"]
            == avant["places_libres"],
            delai_s=40.0, pas_s=1.0,
            message="les places n'ont pas été rendues après le redémarrage")


def _voyage_termine(client: Client, cle: str) -> dict[str, Any] | None:
    """Retrouve le voyage par sa clé d'idempotence, s'il est conclu."""
    voyages = client.get("/supervision/workflows")["voyages"]
    for resume in voyages:
        detail = client.get(f"/supervision/workflows/{resume['workflow_id']}")
        if detail.get("cle_idempotence") == cle and detail["termine"]:
            return detail
    return None
