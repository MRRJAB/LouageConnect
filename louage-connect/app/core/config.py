# -*- coding: utf-8 -*-
"""Paramètres de la plateforme LouageConnect.

Tout est surchargeable par variable d'environnement. Les secrets ne sont
jamais écrits en dur ailleurs que dans les valeurs de développement, qui ne
valent que pour un poste local n'écoutant que sur 127.0.0.1.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

RACINE = Path(__file__).resolve().parents[2]
RACINE_PROJET = RACINE.parent

load_dotenv(RACINE / ".env")


def _texte(nom: str, defaut: str) -> str:
    valeur = os.getenv(nom)
    return valeur if valeur not in (None, "") else defaut


def _entier(nom: str, defaut: int) -> int:
    try:
        return int(_texte(nom, str(defaut)))
    except ValueError:
        return defaut


def _reel(nom: str, defaut: float) -> float:
    try:
        return float(_texte(nom, str(defaut)))
    except ValueError:
        return defaut


def _booleen(nom: str, defaut: bool) -> bool:
    return _texte(nom, "1" if defaut else "0").strip().lower() in (
        "1", "true", "vrai", "oui", "yes", "on")


@dataclass(frozen=True)
class ReglesComposition:
    """Règles métier de l'orchestrateur, explicites et vérifiables.

    Aucune de ces valeurs n'est apprise : ce sont des paramètres de
    configuration, interprétables et modifiables par l'exploitant.
    """

    #: Nombre maximal de correspondances d'un itinéraire (1 = deux segments).
    correspondances_max: int = 1
    #: Marge de sécurité minimale entre l'arrivée d'un segment et le départ
    #: estimé du suivant, en minutes.
    marge_correspondance_min_minutes: float = 20.0
    #: Marge au-delà de laquelle une correspondance est jugée confortable.
    marge_correspondance_confort_minutes: float = 45.0
    #: Attente maximale acceptée sur place pour une correspondance.
    attente_correspondance_max_minutes: float = 240.0
    #: Nombre maximal d'itinéraires retournés pour une recherche.
    resultats_max: int = 12
    #: Durée de vie d'un workflow de réservation avant abandon, en secondes.
    duree_vie_workflow_s: float = 900.0
    #: Places maximales par demande de réservation (aligné sur les stations).
    places_max_par_demande: int = 4


@dataclass(frozen=True)
class Parametres:
    """Configuration complète de la plateforme."""

    nom: str = "LouageConnect"
    version: str = "1.0.0"
    version_contrat: str = "1.0.0"
    hote: str = _texte("LC_HOTE", "127.0.0.1")
    port: int = _entier("LC_PORT", 8000)

    chemin_base: Path = field(default_factory=lambda: Path(
        _texte("LC_BASE", str(RACINE_PROJET / "data" / "louageconnect.db"))))
    chemin_catalogue: Path = field(default_factory=lambda: Path(
        _texte("LC_CATALOGUE", str(RACINE / "config" / "stations.yaml"))))

    # Sécurité de la plateforme elle-même
    jwt_secret: str = _texte("LC_JWT_SECRET", "dev-secret-jwt-louageconnect")
    jwt_duree_s: int = _entier("LC_JWT_DUREE_S", 8 * 3600)
    cle_admin: str = _texte("LC_CLE_ADMIN", "dev-cle-admin-louageconnect")
    #: Clé que les stations présentent en appelant le récepteur de webhooks.
    #: La valeur de développement est celle que les deux stations utilisent
    #: par défaut (``LOUAGECONNECT_WEBHOOK_KEY``), afin que la chaîne
    #: fonctionne sans configuration sur un poste local.
    cle_webhook: str = _texte("LC_CLE_WEBHOOK", "dev-cle-webhook")

    # Journalisation technique des appels de services Web
    journal_appels_max: int = _entier("LC_JOURNAL_MAX", 2000)
    journal_corps: bool = _booleen("LC_JOURNAL_CORPS", True)
    journal_corps_max_octets: int = _entier("LC_JOURNAL_CORPS_MAX", 4000)

    # Interfaces autorisées (navigateur local uniquement)
    cors_origines: tuple[str, ...] = (
        "http://127.0.0.1:5173", "http://localhost:5173",
        "http://127.0.0.1:4173", "http://localhost:4173",
    )

    regles: ReglesComposition = field(default_factory=ReglesComposition)

    def repertoire_base(self) -> Path:
        return self.chemin_base.parent


PARAMETRES = Parametres()
REGLES = PARAMETRES.regles
