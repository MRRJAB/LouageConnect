# -*- coding: utf-8 -*-
"""Outils partagés par les tests d'intégration.

Un client HTTP minimal, un client SOAP brut (enveloppes écrites à la main,
pour vérifier le contrat tel qu'il passe sur le fil) et quelques aides
d'attente. Tout passe par les adresses publiées ; aucun test n'ouvre une base
de données d'une station.
"""
from __future__ import annotations

import os
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Optional

import httpx
from lxml import etree

NS_SOAP11 = "http://schemas.xmlsoap.org/soap/envelope/"
NS_STATION = "http://louageconnect.tn/station/gafsa"
ESPACES = {"env": NS_SOAP11, "st": NS_STATION}


# --------------------------------------------------------------------------- #
# Adresses et secrets
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Adresses:
    """Adresses et clés du banc de test, toutes surchargeables."""

    plateforme: str = os.getenv("LC_URL", "http://127.0.0.1:8000")
    gafsa: str = os.getenv("GAFSA_URL", "http://127.0.0.1:8081")
    sfax: str = os.getenv("SFAX_URL", "http://127.0.0.1:8082")

    cle_admin_plateforme: str = os.getenv("LC_CLE_ADMIN",
                                          "dev-cle-admin-louageconnect")
    cle_webhook: str = os.getenv("LC_CLE_WEBHOOK", "dev-cle-webhook")
    cle_service_gafsa: str = os.getenv("LC_CLE_GAFSA", "dev-cle-service-gafsa")
    cle_admin_gafsa: str = os.getenv("LC_CLE_ADMIN_GAFSA", "dev-cle-admin-gafsa")
    cle_service_sfax: str = os.getenv("LC_CLE_SFAX", "dev-cle-service-sfax")
    cle_admin_sfax: str = os.getenv("SFAX_ADMIN_KEY", "dev-cle-admin-sfax")

    agent_gafsa: str = os.getenv("GAFSA_AGENT", "agent.gafsa")
    mot_de_passe_gafsa: str = os.getenv("GAFSA_AGENT_PASSWORD", "agent-gafsa-2026")
    agent_sfax: str = os.getenv("SFAX_AGENT", "agent.sfax")
    mot_de_passe_sfax: str = os.getenv("SFAX_AGENT_PASSWORD", "agent-sfax-2026")

    @property
    def soap_gafsa(self) -> str:
        return self.gafsa + "/ws"

    @property
    def wsdl_gafsa(self) -> str:
        return self.gafsa + "/ws/station.wsdl"

    @property
    def xsd_gafsa(self) -> str:
        return self.gafsa + "/ws/station-gafsa.xsd"


ADRESSES = Adresses()


# --------------------------------------------------------------------------- #
# Client HTTP
# --------------------------------------------------------------------------- #
class ErreurAppel(AssertionError):
    """Un service a répondu une erreur là où le test en attendait une réussie."""

    def __init__(self, methode: str, url: str, statut: int, corps: str) -> None:
        super().__init__(f"{methode} {url} → HTTP {statut} : {corps[:300]}")
        self.statut = statut
        self.corps = corps


class Client:
    """Client HTTP d'un service, avec les en-têtes du projet."""

    def __init__(self, base: str, prefixe: str = "", delai: float = 20.0) -> None:
        self.base = base.rstrip("/")
        self.prefixe = prefixe
        self.http = httpx.Client(timeout=delai)
        self.jeton: Optional[str] = None
        self.cle_api: Optional[str] = None

    def fermer(self) -> None:
        self.http.close()

    def url(self, chemin: str, avec_prefixe: bool = True) -> str:
        return self.base + (self.prefixe if avec_prefixe else "") + chemin

    def brut(self, methode: str, chemin: str, *, corps: Any = None,
             parametres: Optional[dict[str, Any]] = None,
             jeton: Optional[str] = None, cle_api: Optional[str] = None,
             entetes: Optional[dict[str, str]] = None,
             avec_prefixe: bool = True,
             sans_authentification: bool = False) -> httpx.Response:
        """Réponse telle quelle : c'est la forme utilisée pour tester les erreurs."""
        tetes: dict[str, str] = {"Accept": "application/json"}
        if not sans_authentification:
            valeur_jeton = jeton if jeton is not None else self.jeton
            valeur_cle = cle_api if cle_api is not None else self.cle_api
            if valeur_jeton:
                tetes["Authorization"] = f"Bearer {valeur_jeton}"
            if valeur_cle:
                tetes["X-API-Key"] = valeur_cle
        elif jeton or cle_api:
            if jeton:
                tetes["Authorization"] = f"Bearer {jeton}"
            if cle_api:
                tetes["X-API-Key"] = cle_api
        tetes.update(entetes or {})
        return self.http.request(methode, self.url(chemin, avec_prefixe),
                                 json=corps, params=parametres, headers=tetes)

    def appeler(self, methode: str, chemin: str, **options: Any) -> Any:
        reponse = self.brut(methode, chemin, **options)
        if reponse.status_code >= 400:
            raise ErreurAppel(methode, self.url(chemin,
                                                options.get("avec_prefixe", True)),
                              reponse.status_code, reponse.text)
        if reponse.status_code == 204 or not reponse.content:
            return None
        return reponse.json()

    def get(self, chemin: str, **o: Any) -> Any:
        return self.appeler("GET", chemin, **o)

    def post(self, chemin: str, corps: Any = None, **o: Any) -> Any:
        return self.appeler("POST", chemin, corps=corps, **o)

    def patch(self, chemin: str, corps: Any = None, **o: Any) -> Any:
        return self.appeler("PATCH", chemin, corps=corps, **o)

    def delete(self, chemin: str, **o: Any) -> Any:
        return self.appeler("DELETE", chemin, **o)


def message_erreur(reponse: httpx.Response) -> str:
    """Message lisible d'une réponse d'erreur, quel que soit le service."""
    try:
        charge = reponse.json()
    except ValueError:
        return reponse.text
    if isinstance(charge, dict):
        erreur = charge.get("erreur")
        if isinstance(erreur, dict):
            return str(erreur.get("message", ""))
        if isinstance(charge.get("detail"), str):
            return charge["detail"]
        if isinstance(charge.get("detail"), list):
            return str(charge["detail"])
    return reponse.text


def code_erreur(reponse: httpx.Response) -> Optional[str]:
    try:
        erreur = reponse.json().get("erreur")
    except (ValueError, AttributeError):
        return None
    return erreur.get("code") if isinstance(erreur, dict) else None


# --------------------------------------------------------------------------- #
# SOAP brut
# --------------------------------------------------------------------------- #
GABARIT_ENVELOPPE = """<?xml version="1.0" encoding="UTF-8"?>
<env:Envelope xmlns:env="{ns_env}" xmlns:st="{ns_st}">
  <env:Header>{entete}</env:Header>
  <env:Body>{corps}</env:Body>
</env:Envelope>"""

GABARIT_AUTH = """
    <st:Authentification>
      {cle}{jeton}{correlation}
    </st:Authentification>"""


def enveloppe(corps: str, *, cle_service: Optional[str] = None,
              jeton: Optional[str] = None,
              correlation: Optional[str] = None,
              avec_entete: bool = True) -> str:
    """Construit une enveloppe SOAP 1.1 complète."""
    entete = ""
    if avec_entete:
        entete = GABARIT_AUTH.format(
            cle=f"<st:cleService>{cle_service}</st:cleService>" if cle_service else "",
            jeton=f"<st:jeton>{jeton}</st:jeton>" if jeton else "",
            correlation=(f"<st:correlationId>{correlation}</st:correlationId>"
                         if correlation else ""))
    return GABARIT_ENVELOPPE.format(ns_env=NS_SOAP11, ns_st=NS_STATION,
                                    entete=entete, corps=corps)


def appeler_soap(contenu: str, *, adresse: Optional[str] = None,
                 action: str = "", delai: float = 20.0) -> httpx.Response:
    """Envoie une enveloppe SOAP 1.1 et renvoie la réponse HTTP brute."""
    return httpx.post(adresse or ADRESSES.soap_gafsa, content=contenu.encode("utf-8"),
                      headers={"Content-Type": "text/xml; charset=utf-8",
                               "SOAPAction": action},
                      timeout=delai)


def arbre(reponse: httpx.Response) -> etree._Element:
    return etree.fromstring(reponse.content)


def est_fault(reponse: httpx.Response) -> bool:
    return arbre(reponse).find(f".//{{{NS_SOAP11}}}Fault") is not None


def detail_fault(reponse: httpx.Response) -> dict[str, Optional[str]]:
    """Extrait le code, le message et le détail structuré d'un SOAP Fault."""
    racine = arbre(reponse)
    fault = racine.find(f".//{{{NS_SOAP11}}}Fault")
    assert fault is not None, f"Réponse sans SOAP Fault : {reponse.text[:400]}"
    resultat: dict[str, Optional[str]] = {
        "faultcode": _texte(fault.find("faultcode")),
        "faultstring": _texte(fault.find("faultstring")),
        "code": None, "message": None, "details": None,
    }
    erreur = fault.find(f".//{{{NS_STATION}}}ErreurMetier")
    if erreur is not None:
        resultat["code"] = _texte(erreur.find(f"{{{NS_STATION}}}code"))
        resultat["message"] = _texte(erreur.find(f"{{{NS_STATION}}}message"))
        resultat["details"] = _texte(erreur.find(f"{{{NS_STATION}}}details"))
    return resultat


def _texte(element: Optional[etree._Element]) -> Optional[str]:
    return element.text if element is not None else None


def valeurs(reponse: httpx.Response, nom: str) -> list[str]:
    """Toutes les valeurs textuelles d'un élément du corps de la réponse."""
    return [e.text for e in arbre(reponse).iter(f"{{{NS_STATION}}}{nom}")
            if e.text is not None]


def valeur(reponse: httpx.Response, nom: str) -> Optional[str]:
    trouvees = valeurs(reponse, nom)
    return trouvees[0] if trouvees else None


# --------------------------------------------------------------------------- #
# Aides
# --------------------------------------------------------------------------- #
def identifiant(prefixe: str = "test") -> str:
    return f"{prefixe}-{uuid.uuid4().hex[:10]}"


def attendre(condition: Callable[[], Any], *, delai_s: float = 10.0,
             pas_s: float = 0.25, message: str = "condition non remplie") -> Any:
    """Attend qu'une condition observable par service Web devienne vraie."""
    limite = time.monotonic() + delai_s
    dernier: Any = None
    while time.monotonic() < limite:
        dernier = condition()
        if dernier:
            return dernier
        time.sleep(pas_s)
    raise AssertionError(f"{message} (après {delai_s} s)")
