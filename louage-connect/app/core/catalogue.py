# -*- coding: utf-8 -*-
"""Catalogue statique des stations partenaires.

Lecture de ``config/stations.yaml``. Ce module remplace tout annuaire
dynamique : il n'y a ni UDDI, ni enregistrement de services à l'exécution.
Une station partenaire est connue parce qu'elle figure dans le fichier de
configuration, et seulement pour cette raison.

Le catalogue ne porte aucune donnée métier : il indique comment joindre un
service Web, pas ce que ce service contient.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

from app.core.errors import RequeteInvalide, RessourceIntrouvable

RACINE = Path(__file__).resolve().parents[2]
CHEMIN_DEFAUT = RACINE / "config" / "stations.yaml"

PROTOCOLES = ("SOAP", "REST")


@dataclass(frozen=True)
class Authentification:
    """Référence du secret d'accès à une station (jamais le secret lui-même)."""

    type: str
    champ_cle: str
    variable_env: str
    element: Optional[str] = None
    valeur_defaut_dev: Optional[str] = None

    def cle(self) -> str:
        """Secret courant : variable d'environnement, sinon valeur de développement.

        Les secrets de production viennent exclusivement de l'environnement.
        La valeur de développement permet de démarrer le projet sur un poste
        local sans configuration préalable ; elle est inoffensive car les
        services n'écoutent que sur l'interface locale.
        """
        valeur = os.getenv(self.variable_env)
        if valeur:
            return valeur
        if self.valeur_defaut_dev:
            return self.valeur_defaut_dev
        raise RequeteInvalide(
            f"Secret d'accès absent : définissez la variable "
            f"d'environnement {self.variable_env}.")


@dataclass(frozen=True)
class Politique:
    """Délais et politique de reprise appliqués aux appels d'une station."""

    delai_connexion_s: float = 3.0
    delai_lecture_s: float = 8.0
    delai_total_s: float = 12.0
    tentatives_max: int = 3
    attente_initiale_s: float = 0.4
    facteur_recul: float = 2.0
    seuil_disjoncteur: int = 4
    duree_disjoncteur_s: float = 20.0

    def attente(self, tentative: int) -> float:
        """Recul exponentiel avant la tentative n° ``tentative`` (1 = première)."""
        return self.attente_initiale_s * (self.facteur_recul ** max(0, tentative - 1))


@dataclass(frozen=True)
class StationPartenaire:
    """Une station telle que le fichier de configuration la décrit."""

    id: str
    nom: str
    ville: str
    protocole: str
    actif: bool
    version_contrat_attendue: str
    base_url: str
    adresse_service: str
    adresse_contrat: str
    authentification: Authentification
    politique: Politique
    prefixe_identifiant: str
    administration: Optional[Authentification] = None
    adresse_schema: Optional[str] = None
    adresse_documentation: Optional[str] = None
    espace_noms: Optional[str] = None
    service_wsdl: Optional[str] = None
    port_wsdl: Optional[str] = None
    extra: dict[str, Any] = field(default_factory=dict)

    def authentification_admin(self) -> Authentification:
        """Identité d'exploitation, si la station en déclare une."""
        if self.administration is None:
            raise RequeteInvalide(
                f"La station « {self.id} » ne déclare aucune identité "
                f"d'administration dans le catalogue.")
        return self.administration

    @property
    def est_soap(self) -> bool:
        return self.protocole == "SOAP"

    def identifiant_global(self, identifiant_local: Any) -> str:
        return f"{self.prefixe_identifiant}:{identifiant_local}"

    def resume(self) -> dict[str, Any]:
        """Vue publique du catalogue — aucune valeur de secret n'y figure."""
        return {
            "id": self.id,
            "nom": self.nom,
            "ville": self.ville,
            "protocole": self.protocole,
            "actif": self.actif,
            "version_contrat_attendue": self.version_contrat_attendue,
            "adresse_service": self.adresse_service,
            "adresse_contrat": self.adresse_contrat,
            "adresse_schema": self.adresse_schema,
            "adresse_documentation": self.adresse_documentation,
            "authentification": {
                "type": self.authentification.type,
                "champ": self.authentification.champ_cle,
                "variable_env": self.authentification.variable_env,
                "secret_fourni": bool(os.getenv(self.authentification.variable_env)),
            },
            "administration": None if self.administration is None else {
                "type": self.administration.type,
                "champ": self.administration.champ_cle,
                "variable_env": self.administration.variable_env,
                "secret_fourni": bool(os.getenv(self.administration.variable_env)),
            },
            "politique": {
                "delai_connexion_s": self.politique.delai_connexion_s,
                "delai_lecture_s": self.politique.delai_lecture_s,
                "delai_total_s": self.politique.delai_total_s,
                "tentatives_max": self.politique.tentatives_max,
                "seuil_disjoncteur": self.politique.seuil_disjoncteur,
                "duree_disjoncteur_s": self.politique.duree_disjoncteur_s,
            },
        }


class Catalogue:
    """Ensemble des stations partenaires déclarées."""

    def __init__(self, version: str, stations: list[StationPartenaire],
                 chemin: Path) -> None:
        self.version = version
        self.chemin = chemin
        self._stations = {station.id: station for station in stations}

    def __len__(self) -> int:
        return len(self._stations)

    def toutes(self, actives_seulement: bool = True) -> list[StationPartenaire]:
        stations = list(self._stations.values())
        if actives_seulement:
            stations = [s for s in stations if s.actif]
        return sorted(stations, key=lambda s: s.id)

    def identifiants(self, actives_seulement: bool = True) -> list[str]:
        return [s.id for s in self.toutes(actives_seulement)]

    def station(self, station_id: str) -> StationPartenaire:
        station = self._stations.get(station_id)
        if station is None:
            raise RessourceIntrouvable(
                f"Station « {station_id} » absente du catalogue des partenaires.",
                {"stations_connues": sorted(self._stations)})
        return station

    def pour_identifiant(self, identifiant_global: str) -> tuple[StationPartenaire, str]:
        """Décompose « gafsa:12 » en (station, « 12 »)."""
        if ":" not in str(identifiant_global):
            raise RequeteInvalide(
                "Identifiant global attendu sous la forme « station:numero », "
                f"reçu « {identifiant_global} ».")
        prefixe, local = str(identifiant_global).split(":", 1)
        for station in self._stations.values():
            if station.prefixe_identifiant == prefixe:
                return station, local
        raise RessourceIntrouvable(
            f"Aucune station partenaire ne porte le préfixe « {prefixe} ».",
            {"prefixes_connus": sorted(
                s.prefixe_identifiant for s in self._stations.values())})

    def resume(self) -> dict[str, Any]:
        return {
            "version_catalogue": self.version,
            "fichier": str(self.chemin),
            "annuaire_dynamique": False,
            "stations": [s.resume() for s in self.toutes(actives_seulement=False)],
        }


def _politique(defauts: dict[str, Any], brut: dict[str, Any]) -> Politique:
    valeurs = {**defauts}
    for champ in Politique.__dataclass_fields__:  # type: ignore[attr-defined]
        if champ in brut:
            valeurs[champ] = brut[champ]
    connus = {c: v for c, v in valeurs.items()
              if c in Politique.__dataclass_fields__}  # type: ignore[attr-defined]
    return Politique(**connus)


def _authentification(brut: Optional[dict[str, Any]]) -> Optional[Authentification]:
    """Construit un bloc d'authentification optionnel du catalogue."""
    if not brut:
        return None
    if not brut.get("variable_env") or not brut.get("champ_cle"):
        raise RequeteInvalide(
            "Bloc d'authentification incomplet : « champ_cle » et "
            "« variable_env » sont obligatoires.")
    return Authentification(
        type=str(brut.get("type", "entete_http")),
        champ_cle=str(brut["champ_cle"]),
        variable_env=str(brut["variable_env"]),
        element=brut.get("element"),
        valeur_defaut_dev=brut.get("valeur_defaut_dev"),
    )


def charger(chemin: Optional[Path | str] = None) -> Catalogue:
    """Charge et valide le catalogue des stations partenaires."""
    chemin = Path(chemin) if chemin else CHEMIN_DEFAUT
    if not chemin.exists():
        raise RequeteInvalide(
            f"Fichier de configuration des stations introuvable : {chemin}")
    with chemin.open(encoding="utf-8") as fichier:
        document = yaml.safe_load(fichier) or {}

    defauts = document.get("defauts") or {}
    brutes = document.get("stations") or []
    if not brutes:
        raise RequeteInvalide(
            f"Aucune station partenaire déclarée dans {chemin}.")

    stations: list[StationPartenaire] = []
    for brut in brutes:
        manquants = [c for c in ("id", "protocole", "base_url", "adresse_service",
                                 "adresse_contrat") if not brut.get(c)]
        if manquants:
            raise RequeteInvalide(
                f"Station mal déclarée dans {chemin.name} : champs manquants "
                f"{manquants}.", {"station": brut.get("id")})
        protocole = str(brut["protocole"]).upper()
        if protocole not in PROTOCOLES:
            raise RequeteInvalide(
                f"Protocole « {protocole} » non pris en charge "
                f"(attendu : {', '.join(PROTOCOLES)}).",
                {"station": brut["id"]})

        auth_brut = brut.get("authentification") or {}
        if not auth_brut.get("variable_env") or not auth_brut.get("champ_cle"):
            raise RequeteInvalide(
                "Bloc « authentification » incomplet : « champ_cle » et "
                "« variable_env » sont obligatoires.",
                {"station": brut["id"]})

        stations.append(StationPartenaire(
            id=str(brut["id"]),
            nom=brut.get("nom") or str(brut["id"]),
            ville=brut.get("ville") or "",
            protocole=protocole,
            actif=bool(brut.get("actif", True)),
            version_contrat_attendue=str(brut.get("version_contrat_attendue", "1.0.0")),
            base_url=str(brut["base_url"]).rstrip("/"),
            adresse_service=str(brut["adresse_service"]),
            adresse_contrat=str(brut["adresse_contrat"]),
            adresse_schema=brut.get("adresse_schema"),
            adresse_documentation=brut.get("adresse_documentation"),
            espace_noms=brut.get("espace_noms"),
            service_wsdl=brut.get("service_wsdl"),
            port_wsdl=brut.get("port_wsdl"),
            prefixe_identifiant=str(brut.get("prefixe_identifiant") or brut["id"]),
            authentification=Authentification(
                type=str(auth_brut.get("type", "entete_http")),
                champ_cle=str(auth_brut["champ_cle"]),
                variable_env=str(auth_brut["variable_env"]),
                element=auth_brut.get("element"),
                valeur_defaut_dev=auth_brut.get("valeur_defaut_dev"),
            ),
            politique=_politique(defauts, brut),
            administration=_authentification(brut.get("administration")),
        ))

    return Catalogue(str(document.get("version_catalogue", "1.0.0")), stations, chemin)
