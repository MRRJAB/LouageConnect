# -*- coding: utf-8 -*-
"""Schémas d'entrée et de sortie de l'API de la plateforme.

Ces modèles constituent le contrat REST de LouageConnect, publié en OpenAPI.
La plateforme est ainsi elle-même un fournisseur de services, et pas seulement
un consommateur : les interfaces React ne connaissent que ce contrat.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class Modele(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")


# --------------------------------------------------------------------------- #
# Comptes voyageurs
# --------------------------------------------------------------------------- #
class Inscription(Modele):
    identifiant: str = Field(min_length=3, max_length=50)
    nom_complet: str = Field(min_length=2, max_length=80)
    mot_de_passe: str = Field(min_length=6, max_length=128)
    telephone: Optional[str] = Field(default=None, max_length=20)


class Connexion(Modele):
    identifiant: str = Field(min_length=2, max_length=50)
    mot_de_passe: str = Field(min_length=4, max_length=128)


class Jeton(Modele):
    access_token: str
    token_type: str = "bearer"
    expire_dans: int
    role: str
    nom_complet: str
    voyageur_id: Optional[int] = None


# --------------------------------------------------------------------------- #
# Recherche
# --------------------------------------------------------------------------- #
class DemandeRecherche(Modele):
    ville_depart: str = Field(min_length=2, max_length=60)
    ville_arrivee: str = Field(min_length=2, max_length=60)
    nb_places: int = Field(default=1, ge=1, le=4)
    tri: str = Field(default="EQUILIBRE",
                     description="EQUILIBRE | RAPIDE | ECONOMIQUE | ATTENTE | DIRECT")
    inclure_non_garantis: bool = True
    rafraichir: bool = Field(
        default=False,
        description="Force la reconstruction du graphe par appel des stations.")


# --------------------------------------------------------------------------- #
# Réservation
# --------------------------------------------------------------------------- #
class DemandeReservation(Modele):
    """Demande de réservation d'un itinéraire issu d'une recherche.

    L'itinéraire est transmis tel que la recherche l'a renvoyé : la plateforme
    revérifie ses segments avant d'engager le moindre appel de station.
    """

    itineraire: dict[str, Any] = Field(
        description="Itinéraire complet retourné par /recherche.")
    nom_passager: str = Field(min_length=2, max_length=80)
    nb_places: int = Field(default=1, ge=1, le=4)
    telephone: Optional[str] = Field(default=None, max_length=20)
    confirmer: bool = Field(
        default=True,
        description="Faux : s'arrête après le blocage des places.")


class DemandeIntention(Modele):
    """Déclaration d'une intention de voyage, satisfaite ou non.

    La date et le créneau sont ceux du déplacement envisagé, pas ceux de la
    déclaration : c'est ce qui permet à un agent de voir la demande d'un
    créneau à venir et d'en déduire un besoin en véhicules.
    """

    ville_depart: str = Field(min_length=2, max_length=60)
    ville_arrivee: str = Field(min_length=2, max_length=60)
    nb_places: int = Field(default=1, ge=1, le=4)
    motif: str = Field(default="ABANDON",
                       description="AUCUNE_OFFRE | COMPLET | ATTENTE_TROP_LONGUE "
                                   "| ABANDON")
    date_souhaitee: Optional[date] = Field(
        default=None, description="Jour du déplacement envisagé (AAAA-MM-JJ).")
    creneau_souhaite: Optional[int] = Field(
        default=None, ge=0, le=23,
        description="Heure de début du créneau envisagé, de 0 à 23.")


# --------------------------------------------------------------------------- #
# Administration et simulation
# --------------------------------------------------------------------------- #
class ReglageHorloge(Modele):
    reference_simulee: Optional[str] = Field(
        default=None,
        description="Date ISO-8601 de départ du temps simulé ; null = horloge réelle.")
    vitesse: float = Field(default=1.0, gt=0, le=10_000)
    propager: bool = Field(
        default=True,
        description="Règle aussi l'horloge des stations partenaires.")


class Sante(Modele):
    statut: str
    plateforme: str
    version: str
    version_contrat: str
    role: str
    horloge: dict[str, Any]
    base_de_donnees: str
    catalogue: dict[str, Any]
    stations: dict[str, Any]
    workflows: dict[str, Any]
