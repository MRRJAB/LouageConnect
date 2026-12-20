# -*- coding: utf-8 -*-
"""Graphe du réseau de transport.

Le graphe est **entièrement construit à partir des réponses des services Web**
des stations partenaires : chaque appel de l'opération « trajets » d'une
station fournit ses arêtes. Aucune liaison n'est écrite dans la configuration
ni dans le code.

* sommet = ville ;
* arête orientée = trajet proposé par une station (ville de départ → ville
  d'arrivée), porteuse de la durée, de la distance et du tarif publiés.

La recherche d'itinéraires est une énumération bornée des chemins de longueur
1 ou 2 (une correspondance au maximum, valeur configurable). À cette échelle —
quelques dizaines de villes, deux stations — l'énumération est exacte et
immédiate ; elle est de surcroît explicable, ce qu'un parcours heuristique ne
serait pas. Un parcours en largeur fournit en complément la distance en nombre
de segments, utilisée pour diagnostiquer les destinations hors de portée.

Le graphe est mis en cache quelques secondes : une recherche d'itinéraire fait
ainsi deux appels de service au lieu de dix, sans jamais servir une vue
périmée.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from app.adaptateurs import fabrique
from app.core import clock
from app.core.config import REGLES
from app.core.errors import ErreurStation
from app.modele.commun import Trajet

#: Durée de validité du graphe en cache, en secondes de temps réel.
DUREE_CACHE_S = 5.0


@dataclass
class Arete:
    """Un trajet du réseau, tel qu'une station le publie."""

    trajet: Trajet

    @property
    def depart(self) -> str:
        return self.trajet.ville_depart

    @property
    def arrivee(self) -> str:
        return self.trajet.ville_arrivee

    @property
    def station_id(self) -> str:
        return self.trajet.station_id


@dataclass
class Graphe:
    """Vue du réseau à un instant donné, et la provenance de chaque arête."""

    construit_le: str
    #: ville de départ -> arêtes partant de cette ville
    sortantes: dict[str, list[Arete]] = field(default_factory=dict)
    villes: set[str] = field(default_factory=set)
    #: stations effectivement interrogées, et celles qui ont échoué
    stations_interrogees: list[str] = field(default_factory=list)
    stations_en_echec: dict[str, str] = field(default_factory=dict)
    duree_construction_ms: float = 0.0

    # ------------------------------------------------------------------ #
    # Construction
    # ------------------------------------------------------------------ #
    def ajouter(self, trajet: Trajet) -> None:
        arete = Arete(trajet)
        self.sortantes.setdefault(arete.depart, []).append(arete)
        self.villes.add(arete.depart)
        self.villes.add(arete.arrivee)

    # ------------------------------------------------------------------ #
    # Lectures
    # ------------------------------------------------------------------ #
    def aretes_depuis(self, ville: str) -> list[Arete]:
        return list(self.sortantes.get(ville, ()))

    def nb_aretes(self) -> int:
        return sum(len(aretes) for aretes in self.sortantes.values())

    def ville_connue(self, ville: str) -> bool:
        return ville in self.villes

    def normaliser(self, ville: str) -> Optional[str]:
        """Retrouve une ville du graphe, à la casse et aux espaces près."""
        if not ville:
            return None
        cible = ville.strip().casefold()
        for connue in self.villes:
            if connue.casefold() == cible:
                return connue
        return None

    # ------------------------------------------------------------------ #
    # Parcours
    # ------------------------------------------------------------------ #
    def chemins(self, depart: str, arrivee: str,
                correspondances_max: Optional[int] = None
                ) -> list[list[Arete]]:
        """Énumère les chemins simples de ``depart`` à ``arrivee``.

        Les chemins sont retournés par longueur croissante : les directs
        d'abord, puis ceux à une correspondance. Aucune ville n'est visitée
        deux fois, ce qui exclut les détours absurdes.
        """
        if correspondances_max is None:
            correspondances_max = REGLES.correspondances_max
        segments_max = max(1, correspondances_max + 1)
        if depart == arrivee:
            return []

        resultats: list[list[Arete]] = []
        # Parcours en profondeur borné : la profondeur maximale est 2 par
        # défaut, l'exploration reste donc minuscule et exhaustive.
        pile: list[tuple[str, list[Arete], set[str]]] = [(depart, [], {depart})]
        while pile:
            ville, chemin, visitees = pile.pop()
            if len(chemin) >= segments_max:
                continue
            for arete in self.aretes_depuis(ville):
                if arete.arrivee in visitees:
                    continue
                nouveau = chemin + [arete]
                if arete.arrivee == arrivee:
                    resultats.append(nouveau)
                    continue
                if len(nouveau) < segments_max:
                    pile.append((arete.arrivee, nouveau,
                                 visitees | {arete.arrivee}))
        resultats.sort(key=lambda chemin: (
            len(chemin), sum(a.trajet.duree_minutes for a in chemin)))
        return resultats

    def distances_en_segments(self, depart: str) -> dict[str, int]:
        """Parcours en largeur : nombre minimal de segments vers chaque ville.

        Sert au diagnostic d'une recherche infructueuse : la destination est
        hors du réseau, ou accessible mais au-delà du nombre de
        correspondances autorisé.
        """
        distances = {depart: 0}
        file: deque[str] = deque([depart])
        while file:
            ville = file.popleft()
            for arete in self.aretes_depuis(ville):
                if arete.arrivee not in distances:
                    distances[arete.arrivee] = distances[ville] + 1
                    file.append(arete.arrivee)
        return distances

    def villes_atteignables(self, depart: str,
                            correspondances_max: Optional[int] = None
                            ) -> dict[str, int]:
        """Villes joignables dans la limite de correspondances configurée."""
        if correspondances_max is None:
            correspondances_max = REGLES.correspondances_max
        limite = correspondances_max + 1
        return {ville: segments
                for ville, segments in self.distances_en_segments(depart).items()
                if 0 < segments <= limite}

    # ------------------------------------------------------------------ #
    # Supervision
    # ------------------------------------------------------------------ #
    def resume(self) -> dict[str, Any]:
        return {
            "construit_le": self.construit_le,
            "duree_construction_ms": round(self.duree_construction_ms, 2),
            "nb_villes": len(self.villes),
            "nb_trajets": self.nb_aretes(),
            "villes": sorted(self.villes),
            "stations_interrogees": list(self.stations_interrogees),
            "stations_en_echec": dict(self.stations_en_echec),
            "correspondances_max": REGLES.correspondances_max,
            "trajets": [
                {
                    "station_id": arete.station_id,
                    "ville_depart": arete.depart,
                    "ville_arrivee": arete.arrivee,
                    "duree_minutes": arete.trajet.duree_minutes,
                    "distance_km": arete.trajet.distance_km,
                    "tarif_dt": arete.trajet.tarif_dt,
                    "louages_en_file": arete.trajet.louages_en_file,
                    "places_disponibles_immediates":
                        arete.trajet.places_disponibles_immediates,
                }
                for aretes in self.sortantes.values() for arete in aretes
            ],
        }


# --------------------------------------------------------------------------- #
# Construction depuis les services Web
# --------------------------------------------------------------------------- #
_verrou = threading.Lock()
_cache: Optional[tuple[float, Graphe]] = None


def construire(correlation_id: Optional[str] = None,
               stations: Optional[Iterable[str]] = None) -> Graphe:
    """Interroge les stations et assemble le graphe du réseau.

    Une station injoignable n'interrompt pas la construction : le graphe est
    assemblé avec les stations qui ont répondu, et l'échec est conservé pour
    que l'interface puisse dire quelle partie du réseau manque. Un réseau
    partiel annoncé comme tel vaut mieux qu'une recherche qui échoue en bloc.
    """
    depart = time.perf_counter()
    graphe = Graphe(construit_le=clock.iso())
    adaptateurs = (
        [fabrique.pour_station(identifiant) for identifiant in stations]
        if stations is not None else fabrique.toutes())

    for adaptateur in adaptateurs:
        try:
            trajets = adaptateur.trajets(correlation_id=correlation_id)
        except ErreurStation as erreur:
            graphe.stations_en_echec[adaptateur.station_id] = (
                f"{erreur.cause} : {erreur.message}")
            continue
        graphe.stations_interrogees.append(adaptateur.station_id)
        for trajet in trajets:
            graphe.ajouter(trajet)

    graphe.duree_construction_ms = (time.perf_counter() - depart) * 1000
    return graphe


def obtenir(correlation_id: Optional[str] = None,
            rafraichir: bool = False) -> Graphe:
    """Graphe courant, reconstruit si le cache a expiré."""
    global _cache
    with _verrou:
        if not rafraichir and _cache is not None:
            pose_le, graphe = _cache
            if (time.monotonic() - pose_le) < DUREE_CACHE_S:
                return graphe
    graphe = construire(correlation_id=correlation_id)
    with _verrou:
        _cache = (time.monotonic(), graphe)
    return graphe


def invalider() -> None:
    """Force la reconstruction du graphe au prochain appel."""
    global _cache
    with _verrou:
        _cache = None
