# -*- coding: utf-8 -*-
"""Fixtures des tests d'intégration.

Les trois services doivent tourner. S'ils ne tournent pas, la suite
**échoue** avec un message qui dit comment les démarrer : un test
d'intégration qui se met en succès parce que la cible est absente ne vaut
rien.

Les tests partagent les mêmes stations que le poste de développement ; ceux
qui ont besoin d'un état connu demandent la fixture ``etat_neuf``, qui
réinitialise les trois services par **leurs propres** opérations
d'administration.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Iterator

import httpx
import pytest

RACINE = Path(__file__).resolve().parents[1]
if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))

from tests_integration.outils import ADRESSES, Client, identifiant  # noqa: E402

#: Points de santé interrogés avant toute exécution.
SANTE = {
    "plateforme (LouageConnect, port 8000)": f"{ADRESSES.plateforme}/sante",
    "station de Gafsa (SOAP, port 8081)": f"{ADRESSES.gafsa}/agent/sante",
    "station de Sfax (REST, port 8082)": f"{ADRESSES.sfax}/sante",
}

MODE_EMPLOI = r"""
Les trois services doivent tourner avant cette suite :

  powershell -ExecutionPolicy Bypass -File scripts\demarrer-tout.ps1 -SansWeb

ou, séparément :
  station-gafsa : mvn spring-boot:run                     (port 8081)
  station-sfax  : python -m uvicorn app.main:app --port 8082
  plateforme    : python -m uvicorn app.main:app --port 8000
"""


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "lent : test qui dure plusieurs secondes")
    config.addinivalue_line("markers", "panne : test injectant une panne réseau")


@pytest.fixture(scope="session", autouse=True)
def services_disponibles() -> None:
    """Vérifie que les trois services répondent avant le premier test."""
    absents = []
    for nom, url in SANTE.items():
        try:
            reponse = httpx.get(url, timeout=5.0)
            if reponse.status_code != 200:
                absents.append(f"{nom} : HTTP {reponse.status_code}")
        except httpx.HTTPError as erreur:
            absents.append(f"{nom} : {erreur}")
    if absents:
        pytest.exit("Services indisponibles :\n  - "
                    + "\n  - ".join(absents) + "\n" + MODE_EMPLOI,
                    returncode=1)


# --------------------------------------------------------------------------- #
# Clients
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="session")
def plateforme() -> Iterator[Client]:
    client = Client(ADRESSES.plateforme)
    yield client
    client.fermer()


@pytest.fixture(scope="session")
def administration() -> Iterator[Client]:
    """Client de la plateforme muni de la clé d'administration."""
    client = Client(ADRESSES.plateforme)
    client.cle_api = ADRESSES.cle_admin_plateforme
    yield client
    client.fermer()


@pytest.fixture(scope="session")
def gafsa() -> Iterator[Client]:
    """Façade d'agent de la station de Gafsa, authentifiée."""
    client = Client(ADRESSES.gafsa, prefixe="/agent")
    jeton = client.post("/auth/token", {
        "identifiant": ADRESSES.agent_gafsa,
        "mot_de_passe": ADRESSES.mot_de_passe_gafsa})
    client.jeton = jeton["access_token"]
    yield client
    client.fermer()


@pytest.fixture(scope="session")
def sfax() -> Iterator[Client]:
    """Service REST de la station de Sfax, authentifié en agent."""
    client = Client(ADRESSES.sfax)
    jeton = client.post("/auth/token", {
        "identifiant": ADRESSES.agent_sfax,
        "mot_de_passe": ADRESSES.mot_de_passe_sfax})
    client.jeton = jeton["access_token"]
    yield client
    client.fermer()


@pytest.fixture(scope="session")
def partenaire_sfax() -> Iterator[Client]:
    """Client « station partenaire » de Sfax : clé de service, pas de jeton."""
    client = Client(ADRESSES.sfax)
    client.cle_api = ADRESSES.cle_service_sfax
    yield client
    client.fermer()


# --------------------------------------------------------------------------- #
# État des services
# --------------------------------------------------------------------------- #
def reinitialiser_tout(gafsa: Client, sfax: Client, administration: Client,
                       conserver_voyageurs: bool = True) -> None:
    """Remet les trois services dans leur état de départ.

    Chaque service est réinitialisé par sa propre opération d'administration,
    jamais en écrivant dans sa base.
    """
    gafsa.post("/admin/reinitialiser", None,
               parametres={"confirmation": "REINITIALISER-GAFSA"},
               cle_api=ADRESSES.cle_admin_gafsa)
    sfax.post("/admin/reinitialiser", None,
              parametres={"confirmation": "REINITIALISER-SFAX"},
              cle_api=ADRESSES.cle_admin_sfax)
    administration.post("/admin/reinitialiser", None,
                        parametres={"conserver_voyageurs": conserver_voyageurs})
    administration.post("/admin/graphe/invalider")
    administration.post("/admin/catalogue/recharger")


@pytest.fixture
def etat_neuf(gafsa: Client, sfax: Client, administration: Client) -> None:
    """État connu avant un test qui compte les places ou les workflows."""
    reinitialiser_tout(gafsa, sfax, administration)


@pytest.fixture
def voyageur(plateforme: Client) -> dict[str, Any]:
    """Compte voyageur neuf, avec son jeton."""
    compte = plateforme.post("/inscription", {
        "identifiant": identifiant("voyageur"),
        "nom_complet": "Voyageur de test",
        "mot_de_passe": "mot-de-passe-de-test-2026",
        "telephone": "20 000 000"})
    return compte


@pytest.fixture
def horloge_reelle(administration: Client) -> Iterator[None]:
    """Garantit que l'horloge revient au temps réel après le test."""
    yield
    administration.post("/admin/horloge",
                        {"reference_simulee": None, "vitesse": 1.0,
                         "propager": True})


# --------------------------------------------------------------------------- #
# Aides communes aux tests métier
# --------------------------------------------------------------------------- #
@pytest.fixture
def louage_reservable_gafsa(gafsa: Client) -> dict[str, Any]:
    """Un louage de Gafsa où il reste au moins une place réservable."""
    return _louage_reservable(gafsa, "/louages")


@pytest.fixture
def louage_reservable_sfax(sfax: Client) -> dict[str, Any]:
    """Un louage de Sfax où il reste au moins une place réservable."""
    return _louage_reservable(sfax, "/louages")


def _louage_reservable(client: Client, chemin: str) -> dict[str, Any]:
    louages = client.get(chemin, parametres={"actifs_seulement": True})
    candidats = [l for l in louages
                 if l["disponibilite"]["reservable"]
                 and l["disponibilite"]["quota_en_ligne_restant"] >= 1]
    if not candidats:
        pytest.fail("Aucun louage réservable : réinitialisez les stations "
                    "(fixture etat_neuf) avant ce test.")
    return max(candidats,
               key=lambda l: l["disponibilite"]["quota_en_ligne_restant"])


@pytest.fixture(scope="session")
def chemin_racine() -> Path:
    return RACINE


@pytest.fixture(scope="session")
def environnement_sans_proxy() -> Iterator[None]:
    """Neutralise un éventuel proxy système pour les appels en boucle locale."""
    anciens = {cle: os.environ.pop(cle, None)
               for cle in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy")}
    yield
    for cle, valeur in anciens.items():
        if valeur is not None:
            os.environ[cle] = valeur
