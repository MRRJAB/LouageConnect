# -*- coding: utf-8 -*-
"""Itinéraires composés par l'orchestrateur.

Un itinéraire est une suite de un ou deux segments, chaque segment étant un
trajet proposé par une station. Toutes les valeurs d'un itinéraire sont
calculées à partir des réponses des services Web — aucune n'est inventée :

* ``tarif_total_dt`` est la somme des tarifs publiés par les stations ;
* ``duree_trajet_minutes`` la somme des durées publiées ;
* l'attente avant départ vient de l'estimation statistique de la station, et
  reste ``None`` quand la station déclare ses données insuffisantes.

La différence entre « réservable », « estimé » et « non garanti » est portée
explicitement par :attr:`Segment.garantie`, afin que l'interface ne présente
jamais une correspondance incertaine comme un voyage assuré.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Optional

from app.modele.commun import Disponibilite, EstimationAttente

# --------------------------------------------------------------------------- #
# Niveaux de garantie
# --------------------------------------------------------------------------- #
#: Des places sont immédiatement réservables sur un louage identifié.
RESERVABLE = "RESERVABLE"
#: Aucune place libre maintenant, mais la station estime un délai de départ à
#: partir de ses propres observations.
ESTIME = "ESTIME"
#: La liaison existe au contrat, mais rien ne permet d'annoncer un départ :
#: aucune place et aucune estimation exploitable.
NON_GARANTI = "NON_GARANTI"

GARANTIES = (RESERVABLE, ESTIME, NON_GARANTI)

#: Ordre de préférence (du plus sûr au moins sûr).
RANG_GARANTIE = {RESERVABLE: 0, ESTIME: 1, NON_GARANTI: 2}

# --------------------------------------------------------------------------- #
# Faisabilité d'une correspondance
# --------------------------------------------------------------------------- #
#: La marge entre l'arrivée du premier segment et le départ estimé du second
#: dépasse la marge de confort configurée.
CONFORTABLE = "CONFORTABLE"
#: La marge est suffisante mais faible : la correspondance est acceptée en
#: signalant le risque.
JUSTE = "JUSTE"
#: La marge est inférieure au minimum configuré : la correspondance est
#: écartée.
INFAISABLE = "INFAISABLE"
#: Impossible de conclure : le second segment n'a pas d'estimation exploitable.
INDETERMINEE = "INDETERMINEE"


@dataclass
class Segment:
    """Un trajet d'une station, avec ce que la station en dit aujourd'hui."""

    rang: int
    station_id: str
    protocole: str
    ville_depart: str
    ville_arrivee: str
    duree_minutes: int
    distance_km: float
    tarif_dt: float
    garantie: str
    #: Louage proposé pour ce segment, s'il en existe un de réservable.
    louage_id: Optional[str] = None
    immatriculation: Optional[str] = None
    etat_louage: Optional[str] = None
    places_reservables: int = 0
    disponibilite: Optional[Disponibilite] = None
    #: Attente estimée avant le départ, telle que la station la calcule.
    attente_minutes: Optional[float] = None
    attente_min_minutes: Optional[float] = None
    attente_max_minutes: Optional[float] = None
    qualite_estimation: Optional[str] = None
    explication_estimation: Optional[str] = None
    #: Vrai lorsque l'attente annoncée ne concerne plus le louage proposé
    #: mais le suivant : sur une correspondance, le louage en remplissage
    #: sera parti avant l'arrivée du voyageur. L'interface doit le dire,
    #: sans quoi le chiffre serait lu comme une attente à quai.
    estimation_du_louage_suivant: bool = False
    louages_en_file: int = 0

    @property
    def reservable(self) -> bool:
        return self.garantie == RESERVABLE and self.places_reservables > 0

    @property
    def duree_totale_minutes(self) -> Optional[float]:
        """Attente estimée avant départ + durée de route."""
        if self.attente_minutes is None:
            return None
        return self.attente_minutes + self.duree_minutes

    def dict(self) -> dict[str, Any]:
        donnees = asdict(self)
        donnees["disponibilite"] = (self.disponibilite.dict()
                                    if self.disponibilite else None)
        donnees["reservable"] = self.reservable
        donnees["duree_totale_minutes"] = self.duree_totale_minutes
        return donnees

    @classmethod
    def depuis_estimation(cls, segment: "Segment",
                          estimation: EstimationAttente) -> "Segment":
        """Complète un segment avec l'estimation statistique de la station."""
        segment.qualite_estimation = estimation.qualite
        segment.explication_estimation = estimation.explication
        if estimation.exploitable:
            segment.attente_minutes = estimation.minutes_estimees
            segment.attente_min_minutes = estimation.minutes_min
            segment.attente_max_minutes = estimation.minutes_max
        return segment


@dataclass
class Correspondance:
    """Jonction entre deux segments, dans la ville de correspondance."""

    ville: str
    station_arrivee: str
    station_depart: str
    #: Marge entre l'arrivée du premier segment et le départ estimé du second.
    marge_minutes: Optional[float]
    faisabilite: str
    explication: str

    def dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Itineraire:
    """Proposition de voyage : un segment direct ou deux avec correspondance."""

    id: str
    ville_depart: str
    ville_arrivee: str
    type: str                      # DIRECT | COMPOSE
    segments: list[Segment]
    garantie: str
    tarif_total_dt: float
    duree_trajet_minutes: int
    distance_totale_km: float
    nb_correspondances: int
    correspondance: Optional[Correspondance] = None
    places_demandees: int = 1
    #: Attente estimée avant le premier départ (None si non estimable).
    attente_initiale_minutes: Optional[float] = None
    #: Durée de bout en bout : attentes estimées + routes (None si inconnue).
    duree_totale_minutes: Optional[float] = None
    reservable_integralement: bool = False
    avertissements: list[str] = field(default_factory=list)

    def dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "ville_depart": self.ville_depart,
            "ville_arrivee": self.ville_arrivee,
            "type": self.type,
            "garantie": self.garantie,
            "tarif_total_dt": round(self.tarif_total_dt, 3),
            "duree_trajet_minutes": self.duree_trajet_minutes,
            "distance_totale_km": round(self.distance_totale_km, 2),
            "nb_correspondances": self.nb_correspondances,
            "places_demandees": self.places_demandees,
            "attente_initiale_minutes": self.attente_initiale_minutes,
            "duree_totale_minutes": self.duree_totale_minutes,
            "reservable_integralement": self.reservable_integralement,
            "avertissements": list(self.avertissements),
            "segments": [s.dict() for s in self.segments],
            "correspondance": (self.correspondance.dict()
                               if self.correspondance else None),
            "stations": [s.station_id for s in self.segments],
            "protocoles": [s.protocole for s in self.segments],
        }
