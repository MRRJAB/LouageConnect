# -*- coding: utf-8 -*-
"""Modèle métier commun de LouageConnect.

C'est le format pivot de la plateforme. Les deux stations partenaires ont des
contrats techniques différents — XSD/SOAP pour Gafsa, OpenAPI/JSON pour Sfax —
mais décrivent les mêmes notions métier. Chaque adaptateur traduit le contrat
de sa station vers ces classes ; au-delà des adaptateurs, plus aucune ligne de
code ne sait si une information est arrivée en XML ou en JSON.

Conventions du modèle commun :

* tout identifiant est **global** : « gafsa:12 », « sfax:7 », « GFS-A1B2C3 » ;
* toute date est une chaîne ISO-8601 en UTC ;
* tout montant est en dinars tunisiens (TND) ;
* toute durée est en minutes.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Optional

# --------------------------------------------------------------------------- #
# Vocabulaire commun
# --------------------------------------------------------------------------- #
#: États d'un louage, communs aux deux stations.
ETATS_LOUAGE = (
    "EN_ATTENTE",        # dans la file, pas encore en remplissage
    "EN_REMPLISSAGE",    # accepte des voyageurs
    "PRESQUE_COMPLET",   # il reste peu de places
    "COMPLET",           # plus de place libre, tous les passagers pas encore présents
    "PRET_A_PARTIR",     # toutes les places occupées par des passagers présents
    "EN_TRAJET",
    "ARRIVE",
    "ANNULE",
    "INDISPONIBLE",
)

#: États d'un louage qui acceptent encore une réservation.
ETATS_RESERVABLES = ("EN_REMPLISSAGE", "PRESQUE_COMPLET")

#: États d'une réservation, communs aux deux stations.
ETATS_RESERVATION = (
    "TEMPORAIRE",        # place bloquée, en attente de confirmation
    "CONFIRMEE",
    "CHECK_IN_EFFECTUE",
    "UTILISEE",
    "EXPIREE",
    "ANNULEE",
)

#: États d'une réservation qui immobilisent une place.
ETATS_RESERVATION_ACTIFS = ("TEMPORAIRE", "CONFIRMEE", "CHECK_IN_EFFECTUE")


class Enveloppe:
    """Base commune : conversion en dictionnaire pour l'API et la persistance."""

    def dict(self) -> dict[str, Any]:
        return asdict(self)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- #
# Offre de transport
# --------------------------------------------------------------------------- #
@dataclass
class Trajet(Enveloppe):
    """Liaison desservie par une station : une arête du graphe de transport."""

    id: str
    station_id: str
    ville_depart: str
    ville_arrivee: str
    distance_km: float
    duree_minutes: int
    tarif_dt: float
    louages_en_file: int
    places_disponibles_immediates: int

    @property
    def desservi(self) -> bool:
        return self.louages_en_file > 0


@dataclass
class Disponibilite(Enveloppe):
    """Comptabilité des places d'un louage, telle que la station la publie."""

    louage_id: str
    places_capacite: int
    places_libres: int
    places_bloquees: int
    places_reservees: int
    places_occupees: int
    quota_en_ligne_restant: int
    reservable: bool
    etat: str

    @property
    def places_reservables_en_ligne(self) -> int:
        """Places qu'un voyageur peut réellement obtenir à distance.

        C'est le minimum entre les places libres et le quota que la station
        réserve à la vente en ligne : au-delà, les places restantes sont
        gardées pour les voyageurs présents au guichet.
        """
        if not self.reservable:
            return 0
        return max(0, min(self.places_libres, self.quota_en_ligne_restant))


@dataclass
class Louage(Enveloppe):
    """Véhicule d'une station, avec son état de remplissage."""

    id: str
    station_id: str
    vehicule_id: int
    immatriculation: str
    modele: str
    destination: str
    ville_depart: str
    etat: str
    position_file: int
    tarif_dt: float
    duree_minutes: int
    disponibilite: Disponibilite
    cree_le: str
    chauffeur_nom: Optional[str] = None
    remplissage_debut_le: Optional[str] = None
    depart_le: Optional[str] = None
    arrivee_le: Optional[str] = None

    def dict(self) -> dict[str, Any]:
        donnees = asdict(self)
        donnees["disponibilite"] = self.disponibilite.dict()
        return donnees


@dataclass
class Tarif(Enveloppe):
    station_id: str
    ville_depart: str
    ville_arrivee: str
    tarif_dt: float
    distance_km: float
    duree_minutes: int
    devise: str = "TND"


@dataclass
class EntreeFile(Enveloppe):
    rang: int
    louage_id: str
    immatriculation: str
    etat: str
    places_libres: int
    places_occupees: int
    capacite: int


@dataclass
class FileAttente(Enveloppe):
    station_id: str
    destination: str
    ville_depart: str
    tarif_dt: float
    duree_minutes: int
    file: list[EntreeFile] = field(default_factory=list)

    def dict(self) -> dict[str, Any]:
        donnees = asdict(self)
        donnees["file"] = [e.dict() for e in self.file]
        return donnees


# --------------------------------------------------------------------------- #
# Réservations
# --------------------------------------------------------------------------- #
@dataclass
class Reservation(Enveloppe):
    """Réservation détenue par une station partenaire.

    LouageConnect n'invente aucun de ces champs : ils viennent tous de la
    réponse de la station, seule détentrice de la place.
    """

    code: str
    station_id: str
    louage_id: str
    destination: str
    ville_depart: str
    nom_passager: str
    nb_places: int
    etat: str
    source: str
    tarif_total_dt: float
    cree_le: str
    expire_le: Optional[str] = None
    confirme_le: Optional[str] = None
    checkin_le: Optional[str] = None
    cloture_le: Optional[str] = None
    motif: Optional[str] = None
    correlation_id: Optional[str] = None

    @property
    def active(self) -> bool:
        return self.etat in ETATS_RESERVATION_ACTIFS

    @property
    def annulable(self) -> bool:
        """Vrai si une compensation (annulation) a encore un effet utile."""
        return self.etat in ("TEMPORAIRE", "CONFIRMEE")


@dataclass
class ResultatReservation(Enveloppe):
    """Réponse d'une demande de réservation, avec le marqueur d'idempotence."""

    reservation: Reservation
    deja_existante: bool

    def dict(self) -> dict[str, Any]:
        return {"reservation": self.reservation.dict(),
                "deja_existante": self.deja_existante}


# --------------------------------------------------------------------------- #
# Estimation statistique et historique
# --------------------------------------------------------------------------- #
@dataclass
class EstimationAttente(Enveloppe):
    """Estimation du temps de remplissage, calculée par la station.

    Méthode purement statistique et explicable : places manquantes divisées
    par le taux d'arrivée observé. Quand les observations manquent, la station
    renvoie la qualité « INSUFFISANTE » et aucune minute estimée — la
    plateforme ne comble jamais ce vide par une valeur inventée.
    """

    louage_id: str
    destination: str
    places_manquantes: int
    qualite: str
    methode: str
    observations: int
    explication: str
    taux_arrivee_par_heure: Optional[float] = None
    minutes_estimees: Optional[float] = None
    minutes_min: Optional[float] = None
    minutes_max: Optional[float] = None

    @property
    def exploitable(self) -> bool:
        return self.minutes_estimees is not None and self.qualite != "INSUFFISANTE"


@dataclass
class HistoriqueDepart(Enveloppe):
    id: int
    station_id: str
    destination: str
    depart_le: str
    nb_passagers: int
    capacite: int
    taux_occupation: float
    jour_semaine: int
    creneau_heure: int
    origine: str
    immatriculation: Optional[str] = None
    arrivee_le: Optional[str] = None
    duree_remplissage_minutes: Optional[float] = None


# --------------------------------------------------------------------------- #
# Supervision
# --------------------------------------------------------------------------- #
@dataclass
class SanteStation(Enveloppe):
    """État de santé d'une station, obtenu par son service Web."""

    station_id: str
    station_nom: str
    ville: str
    protocole: str
    statut: str
    version_contrat: str
    joignable: bool
    duree_appel_ms: Optional[float] = None
    louages_actifs: Optional[int] = None
    evenements_en_attente: Optional[int] = None
    base_de_donnees: Optional[str] = None
    horloge: Optional[dict[str, Any]] = None
    contrat_compatible: Optional[bool] = None
    erreur: Optional[str] = None
    cause: Optional[str] = None
