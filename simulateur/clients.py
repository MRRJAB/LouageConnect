# -*- coding: utf-8 -*-
"""Clients instrumentés des services Web, pour le simulateur.

Chaque appel est compté et chronométré. C'est une mesure de l'**effort du
voyageur** : combien d'opérations il doit déclencher lui-même, et auprès de
combien de services différents. L'effort déporté sur la plateforme, lui, est
lu dans le journal technique de la plateforme — pas estimé.

Aucun accès direct aux bases : tout passe par les contrats publiés.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx


class EchecService(RuntimeError):
    """Un service a répondu une erreur, ou n'a pas répondu."""

    def __init__(self, service: str, operation: str, message: str,
                 statut: Optional[int] = None, code: Optional[str] = None,
                 details: Optional[dict[str, Any]] = None):
        super().__init__(f"[{service}/{operation}] {message}")
        self.service = service
        self.operation = operation
        self.message = message
        self.statut = statut
        self.code = code
        # Les services renseignent « details » dans leur enveloppe d'erreur :
        # identifiant de workflow, places concernées, motif précis. Les jeter
        # obligerait l'appelant à deviner ; on les garde tels quels.
        self.details = details or {}


@dataclass
class Compteur:
    """Compte les appels émis par l'acteur simulé, service par service."""

    appels: int = 0
    echecs: int = 0
    duree_totale_ms: float = 0.0
    par_service: dict[str, int] = field(default_factory=dict)
    operations: list[dict[str, Any]] = field(default_factory=list)

    def enregistrer(self, service: str, operation: str, duree_ms: float,
                    succes: bool) -> None:
        self.appels += 1
        if not succes:
            self.echecs += 1
        self.duree_totale_ms += duree_ms
        self.par_service[service] = self.par_service.get(service, 0) + 1
        self.operations.append({
            "service": service, "operation": operation,
            "duree_ms": round(duree_ms, 2), "succes": succes,
        })

    def resume(self) -> dict[str, Any]:
        return {
            "appels": self.appels,
            "echecs": self.echecs,
            "services_contactes": sorted(self.par_service),
            "nb_services_contactes": len(self.par_service),
            "appels_par_service": dict(self.par_service),
            "duree_cumulee_ms": round(self.duree_totale_ms, 2),
        }


class ClientService:
    """Client HTTP d'un service Web, lié à un compteur partagé."""

    def __init__(self, nom: str, base: str, compteur: Compteur,
                 prefixe: str = "", delai_s: float = 20.0) -> None:
        self.nom = nom
        self.base = base.rstrip("/")
        self.prefixe = prefixe
        self.compteur = compteur
        self._http = httpx.Client(timeout=delai_s)
        self.jeton: Optional[str] = None
        self.cle_api: Optional[str] = None

    def fermer(self) -> None:
        self._http.close()

    # ------------------------------------------------------------------ #
    def appeler(self, methode: str, chemin: str, *,
                corps: Any = None, parametres: Optional[dict[str, Any]] = None,
                jeton: Optional[str] = None, cle_api: Optional[str] = None,
                correlation: Optional[str] = None,
                cle_idempotence: Optional[str] = None,
                avec_prefixe: bool = True) -> Any:
        url = self.base + (self.prefixe if avec_prefixe else "") + chemin
        entetes: dict[str, str] = {"Accept": "application/json"}
        jeton_effectif = jeton if jeton is not None else self.jeton
        cle_effective = cle_api if cle_api is not None else self.cle_api
        if jeton_effectif:
            entetes["Authorization"] = f"Bearer {jeton_effectif}"
        if cle_effective:
            entetes["X-API-Key"] = cle_effective
        if correlation:
            entetes["X-Correlation-Id"] = correlation
        if cle_idempotence:
            entetes["Idempotency-Key"] = cle_idempotence

        operation = f"{methode} {self.prefixe if avec_prefixe else ''}{chemin}"
        depart = time.perf_counter()
        try:
            reponse = self._http.request(
                methode, url, json=corps, params=parametres, headers=entetes)
        except httpx.HTTPError as erreur:
            duree = (time.perf_counter() - depart) * 1000
            self.compteur.enregistrer(self.nom, operation, duree, False)
            raise EchecService(self.nom, operation,
                               f"service injoignable : {erreur}") from erreur
        duree = (time.perf_counter() - depart) * 1000
        succes = reponse.status_code < 400
        self.compteur.enregistrer(self.nom, operation, duree, succes)

        if not succes:
            message, code, details = _message_erreur(reponse)
            raise EchecService(self.nom, operation, message,
                               reponse.status_code, code, details)
        if reponse.status_code == 204 or not reponse.content:
            return None
        return reponse.json()

    def get(self, chemin: str, **options: Any) -> Any:
        return self.appeler("GET", chemin, **options)

    def post(self, chemin: str, corps: Any = None, **options: Any) -> Any:
        return self.appeler("POST", chemin, corps=corps, **options)

    def delete(self, chemin: str, **options: Any) -> Any:
        return self.appeler("DELETE", chemin, **options)


def _message_erreur(reponse: httpx.Response
                   ) -> tuple[str, Optional[str], dict[str, Any]]:
    try:
        charge = reponse.json()
    except ValueError:
        return reponse.text[:200] or f"HTTP {reponse.status_code}", None, {}
    if isinstance(charge, dict):
        erreur = charge.get("erreur")
        if isinstance(erreur, dict):
            details = erreur.get("details")
            return (str(erreur.get("message")), erreur.get("code"),
                    details if isinstance(details, dict) else {})
        if isinstance(charge.get("detail"), str):
            return charge["detail"], None, {}
        if charge.get("message"):
            return str(charge["message"]), charge.get("code"), {}
    return f"HTTP {reponse.status_code}", None, {}


# --------------------------------------------------------------------------- #
# Fabrique des trois services du banc d'essai
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Adresses:
    """Adresses et secrets du banc d'essai, tous surchargeables."""

    plateforme: str = os.getenv("LC_URL", "http://127.0.0.1:8000")
    gafsa: str = os.getenv("GAFSA_URL", "http://127.0.0.1:8081")
    sfax: str = os.getenv("SFAX_URL", "http://127.0.0.1:8082")

    cle_admin_plateforme: str = os.getenv("LC_CLE_ADMIN",
                                          "dev-cle-admin-louageconnect")
    cle_admin_gafsa: str = os.getenv("GAFSA_ADMIN_KEY", "dev-cle-admin-gafsa")
    cle_admin_sfax: str = os.getenv("SFAX_ADMIN_KEY", "dev-cle-admin-sfax")

    agent_gafsa: str = os.getenv("GAFSA_AGENT", "agent.gafsa")
    mot_de_passe_gafsa: str = os.getenv("GAFSA_AGENT_PASSWORD",
                                        "agent-gafsa-2026")
    agent_sfax: str = os.getenv("SFAX_AGENT", "agent.sfax")
    mot_de_passe_sfax: str = os.getenv("SFAX_AGENT_PASSWORD",
                                       "agent-sfax-2026")


class BancEssai:
    """Les trois services, prêts à être appelés, avec compteurs séparés.

    Deux compteurs distincts : celui du voyageur et celui de l'agent de
    station. Mélanger les deux fausserait la comparaison, car l'expérience
    porte précisément sur l'effort demandé au voyageur.
    """

    def __init__(self, adresses: Optional[Adresses] = None) -> None:
        self.adresses = adresses or Adresses()
        self.compteur_voyageur = Compteur()
        self.compteur_agent = Compteur()

        self.plateforme = ClientService("plateforme", self.adresses.plateforme,
                                        self.compteur_voyageur)
        self.gafsa = ClientService("station-gafsa", self.adresses.gafsa,
                                   self.compteur_voyageur, prefixe="/agent")
        self.sfax = ClientService("station-sfax", self.adresses.sfax,
                                  self.compteur_voyageur)

        # Les gestes d'exploitation (guichet, départs, arrivées) sont comptés
        # à part : ce sont ceux de l'agent, pas ceux du voyageur.
        self.gafsa_agent = ClientService("station-gafsa", self.adresses.gafsa,
                                         self.compteur_agent, prefixe="/agent")
        self.sfax_agent = ClientService("station-sfax", self.adresses.sfax,
                                        self.compteur_agent)

    # ------------------------------------------------------------------ #
    def authentifier_agents(self) -> None:
        """Ouvre une session agent sur chaque station."""
        for client, identifiant, mot_de_passe in (
            (self.gafsa_agent, self.adresses.agent_gafsa,
             self.adresses.mot_de_passe_gafsa),
            (self.sfax_agent, self.adresses.agent_sfax,
             self.adresses.mot_de_passe_sfax),
        ):
            reponse = client.post("/auth/token", {
                "identifiant": identifiant, "mot_de_passe": mot_de_passe})
            client.jeton = reponse["access_token"]
        # Les clients « voyageur » des stations lisent avec le même jeton :
        # une station n'ouvre pas ses données d'exploitation sans identité.
        self.gafsa.jeton = self.gafsa_agent.jeton
        self.sfax.jeton = self.sfax_agent.jeton

    def reinitialiser(self) -> dict[str, Any]:
        """Remet les trois services dans leur état initial.

        Chaque service est réinitialisé par **sa propre** opération
        d'administration ; rien n'est écrit de l'extérieur.
        """
        resultats: dict[str, Any] = {}
        resultats["gafsa"] = self.gafsa_agent.post(
            "/admin/reinitialiser", None,
            parametres={"confirmation": "REINITIALISER-GAFSA"},
            cle_api=self.adresses.cle_admin_gafsa)
        resultats["sfax"] = self.sfax_agent.post(
            "/admin/reinitialiser", None,
            parametres={"confirmation": "REINITIALISER-SFAX"},
            cle_api=self.adresses.cle_admin_sfax)
        resultats["plateforme"] = self.plateforme.post(
            "/admin/reinitialiser", None,
            parametres={"conserver_voyageurs": False},
            cle_api=self.adresses.cle_admin_plateforme)
        self.plateforme.post("/admin/graphe/invalider", None,
                             cle_api=self.adresses.cle_admin_plateforme)
        return resultats

    def etat_services(self) -> dict[str, Any]:
        """Vérifie que les trois services répondent avant toute expérience."""
        etat: dict[str, Any] = {}
        for nom, client, chemin in (
            ("plateforme", self.plateforme, "/sante"),
            ("station-gafsa", self.gafsa_agent, "/sante"),
            ("station-sfax", self.sfax_agent, "/sante"),
        ):
            try:
                etat[nom] = {"joignable": True, "reponse": client.get(chemin)}
            except EchecService as erreur:
                etat[nom] = {"joignable": False, "erreur": str(erreur)}
        return etat

    def fermer(self) -> None:
        for client in (self.plateforme, self.gafsa, self.sfax,
                       self.gafsa_agent, self.sfax_agent):
            client.fermer()
