# -*- coding: utf-8 -*-
"""Schémas Pydantic : contrat de données de l'API REST (base de l'OpenAPI)."""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import EtatLouage, EtatReservation, SourceReservation


class Modele(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")


# --------------------------------------------------------------------------- #
# Référentiel
# --------------------------------------------------------------------------- #
class Chauffeur(Modele):
    id: int
    nom: str
    telephone: str
    numero_permis: str
    actif: bool


class ChauffeurCreation(Modele):
    nom: str = Field(min_length=2, max_length=80)
    telephone: str = Field(min_length=6, max_length=20)
    numero_permis: str = Field(min_length=3, max_length=30)


class Vehicule(Modele):
    id: int
    immatriculation: str
    modele: str
    capacite: int
    chauffeur_id: Optional[int] = None
    chauffeur_nom: Optional[str] = None
    actif: bool


class VehiculeCreation(Modele):
    immatriculation: str = Field(min_length=3, max_length=20)
    modele: str = Field(min_length=2, max_length=50)
    capacite: int = Field(ge=1, le=20)
    chauffeur_id: Optional[int] = None


class Destination(Modele):
    id: int
    ville: str
    distance_km: float
    duree_minutes: int
    tarif_dt: float
    actif: bool


class DestinationCreation(Modele):
    ville: str = Field(min_length=2, max_length=60)
    distance_km: float = Field(gt=0)
    duree_minutes: int = Field(gt=0)
    tarif_dt: float = Field(gt=0)


# --------------------------------------------------------------------------- #
# Trajets et louages
# --------------------------------------------------------------------------- #
class Trajet(Modele):
    """Liaison desservie par la station (ville de départ -> destination)."""

    id: str = Field(description="Identifiant du trajet, préfixé par la station.")
    station_id: str
    ville_depart: str
    ville_arrivee: str
    distance_km: float
    duree_minutes: int
    tarif_dt: float
    louages_en_file: int
    places_disponibles_immediates: int


class Disponibilite(Modele):
    louage_id: str
    places_capacite: int
    places_libres: int
    places_bloquees: int
    places_reservees: int
    places_occupees: int
    quota_en_ligne_restant: int
    reservable: bool
    etat: EtatLouage


class Louage(Modele):
    id: str
    station_id: str
    vehicule_id: int
    immatriculation: str
    modele: str
    chauffeur_nom: Optional[str] = None
    destination: str
    ville_depart: str
    etat: EtatLouage
    position_file: int
    tarif_dt: float
    duree_minutes: int
    disponibilite: Disponibilite
    cree_le: str
    remplissage_debut_le: Optional[str] = None
    depart_le: Optional[str] = None
    arrivee_le: Optional[str] = None


class Tarif(Modele):
    station_id: str
    ville_depart: str
    ville_arrivee: str
    tarif_dt: float
    devise: str = "TND"
    distance_km: float
    duree_minutes: int


class FileAttente(Modele):
    destination: str
    louages: list[Louage]


class HistoriqueDepart(Modele):
    id: int
    destination: str
    immatriculation: Optional[str] = None
    depart_le: str
    arrivee_le: Optional[str] = None
    duree_remplissage_minutes: Optional[float] = None
    nb_passagers: int
    capacite: int
    taux_occupation: float
    jour_semaine: int
    creneau_heure: int
    origine: str


# --------------------------------------------------------------------------- #
# Réservations
# --------------------------------------------------------------------------- #
class ReservationCreation(Modele):
    louage_id: str = Field(description="Identifiant du louage, ex. « sfax:3 ».")
    nom_passager: str = Field(min_length=2, max_length=80)
    telephone: Optional[str] = Field(default=None, max_length=20)
    nb_places: int = Field(default=1, ge=1, le=4)
    source: SourceReservation = SourceReservation.EN_LIGNE
    correlation_id: Optional[str] = Field(default=None, max_length=64)


class Reservation(Modele):
    code: str
    station_id: str
    louage_id: str
    destination: str
    ville_depart: str
    nom_passager: str
    nb_places: int
    etat: EtatReservation
    source: SourceReservation
    tarif_total_dt: float
    cree_le: str
    expire_le: Optional[str] = None
    confirme_le: Optional[str] = None
    checkin_le: Optional[str] = None
    cloture_le: Optional[str] = None
    motif: Optional[str] = None
    correlation_id: Optional[str] = None


class ReservationModification(Modele):
    action: str = Field(description="confirmer | check-in")
    motif: Optional[str] = Field(default=None, max_length=200)


class Annulation(Modele):
    motif: Optional[str] = Field(default=None, max_length=200)


# --------------------------------------------------------------------------- #
# Passagers physiques, départs
# --------------------------------------------------------------------------- #
class PassagerEnregistrement(Modele):
    nom: str = Field(min_length=2, max_length=80)
    nb_places: int = Field(default=1, ge=1, le=4)


class Passager(Modele):
    id: int
    louage_id: str
    nom: str
    nb_places: int
    origine: str
    enregistre_le: str


class DemandeDepart(Modele):
    force: bool = Field(
        default=False,
        description="Départ forcé par l'agent : libère les places des absents "
        "si le taux d'occupation minimal configuré est atteint.",
    )
    motif: Optional[str] = Field(default=None, max_length=200)


class DemandeArrivee(Modele):
    motif: Optional[str] = Field(default=None, max_length=200)


# --------------------------------------------------------------------------- #
# Estimation statistique
# --------------------------------------------------------------------------- #
class EstimationAttente(Modele):
    louage_id: str
    destination: str
    places_manquantes: int
    taux_arrivee_par_heure: Optional[float] = None
    minutes_estimees: Optional[float] = None
    minutes_min: Optional[float] = None
    minutes_max: Optional[float] = None
    qualite: str = Field(description="SUFFISANTE | FAIBLE | INSUFFISANTE")
    methode: str
    observations: int
    explication: str


# --------------------------------------------------------------------------- #
# Authentification et administration
# --------------------------------------------------------------------------- #
class DemandeJeton(Modele):
    identifiant: str = Field(min_length=2, max_length=50)
    mot_de_passe: str = Field(min_length=4, max_length=128)


class Jeton(Modele):
    access_token: str
    token_type: str = "bearer"
    expire_dans: int
    role: str
    nom_complet: str
    station_id: str


class Sante(Modele):
    statut: str
    station_id: str
    station_nom: str
    ville: str
    version_contrat: str
    protocole: str = "REST"
    horloge: dict
    base_de_donnees: str
    louages_actifs: int
    evenements_en_attente: int


class ReglageHorloge(Modele):
    reference_simulee: Optional[str] = Field(
        default=None, description="Date ISO de départ du temps simulé ; null = horloge réelle."
    )
    vitesse: float = Field(default=1.0, gt=0, le=10_000)
