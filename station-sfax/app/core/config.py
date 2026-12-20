# -*- coding: utf-8 -*-
"""Configuration de la station de Sfax.

Tous les paramètres sensibles proviennent de variables d'environnement
(fichier .env chargé au démarrage). Les règles métier sont configurables
afin de pouvoir être ajustées pendant les simulations.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BASE_DIR.parent

load_dotenv(BASE_DIR / ".env")
load_dotenv(PROJECT_ROOT / ".env")


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


@dataclass
class ReglesMetier:
    """Règles métier explicites de la station (aucune heuristique cachée)."""

    # Nombre de places restantes en dessous duquel le louage est PRESQUE_COMPLET.
    seuil_presque_complet: int = field(
        default_factory=lambda: _int("SEUIL_PRESQUE_COMPLET", 2)
    )
    # Durée de validité d'une réservation TEMPORAIRE (blocage de place).
    duree_blocage_secondes: int = field(
        default_factory=lambda: _int("DUREE_BLOCAGE_SECONDES", 180)
    )
    # Délai accordé à un voyageur confirmé pour se présenter à la station.
    delai_presentation_secondes: int = field(
        default_factory=lambda: _int("DELAI_PRESENTATION_SECONDES", 1800)
    )
    # Proportion maximale de la capacité réservable en ligne (le reste est
    # garanti aux voyageurs physiques présents à la station).
    quota_reservation_en_ligne: float = field(
        default_factory=lambda: _float("QUOTA_RESERVATION_EN_LIGNE", 0.75)
    )
    # Proportion minimale de passagers physiquement présents permettant à
    # l'agent de forcer un départ (évite le blocage par des absents).
    occupation_min_depart_force: float = field(
        default_factory=lambda: _float("OCCUPATION_MIN_DEPART_FORCE", 0.625)
    )
    # Nombre maximal de places par réservation.
    places_max_par_reservation: int = field(
        default_factory=lambda: _int("PLACES_MAX_PAR_RESERVATION", 4)
    )


@dataclass
class Parametres:
    station_id: str = os.getenv("STATION_ID", "sfax")
    station_nom: str = os.getenv("STATION_NOM", "Station de Sfax")
    ville: str = os.getenv("STATION_VILLE", "Sfax")
    host: str = os.getenv("STATION_HOST", "127.0.0.1")
    port: int = field(default_factory=lambda: _int("STATION_PORT", 8082))
    base_de_donnees: Path = field(
        default_factory=lambda: Path(
            os.getenv("SFAX_DB", str(BASE_DIR.parent / "data" / "sfax.db"))
        )
    )
    # Secrets
    jwt_secret: str = os.getenv("SFAX_JWT_SECRET", "dev-sfax-jwt-secret-a-changer")
    jwt_algorithme: str = "HS256"
    jwt_duree_minutes: int = field(default_factory=lambda: _int("JWT_DUREE_MINUTES", 480))
    cle_service: str = os.getenv("SFAX_SERVICE_KEY", "dev-cle-service-sfax")
    cle_admin: str = os.getenv("SFAX_ADMIN_KEY", "dev-cle-admin-sfax")
    mot_de_passe_agent_initial: str = os.getenv("SFAX_AGENT_PASSWORD", "agent-sfax-2026")
    # Webhooks vers LouageConnect (facultatif : la station reste autonome)
    webhook_url: str = os.getenv(
        "LOUAGECONNECT_WEBHOOK", "http://127.0.0.1:8000/webhooks/stations"
    )
    webhook_cle: str = os.getenv("LOUAGECONNECT_WEBHOOK_KEY", "dev-cle-webhook")
    webhook_actif: bool = os.getenv("WEBHOOK_ACTIF", "1") not in ("0", "false", "False")
    webhook_intervalle_secondes: float = field(
        default_factory=lambda: _float("WEBHOOK_INTERVALLE", 2.0)
    )
    webhook_tentatives_max: int = field(
        default_factory=lambda: _int("WEBHOOK_TENTATIVES_MAX", 8)
    )
    # Balayage des réservations expirées
    intervalle_expiration_secondes: float = field(
        default_factory=lambda: _float("INTERVALLE_EXPIRATION", 5.0)
    )
    cors_origines: tuple = (
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    )
    regles: ReglesMetier = field(default_factory=ReglesMetier)


parametres = Parametres()
parametres.base_de_donnees.parent.mkdir(parents=True, exist_ok=True)
