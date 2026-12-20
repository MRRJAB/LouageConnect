# -*- coding: utf-8 -*-
"""Recherche d'itinéraires : directs et avec correspondance.

Déroulement d'une recherche :

1. le graphe du réseau est construit en appelant l'opération « trajets » de
   chaque station partenaire ;
2. les chemins de un ou deux segments sont énumérés ;
3. pour chaque segment, la station concernée est interrogée sur ses louages et
   sur son estimation d'attente — c'est elle qui détient la vérité sur les
   places et les délais ;
4. la faisabilité temporelle d'une correspondance est évaluée avec une marge
   de sécurité configurable, à partir des durées et des estimations publiées ;
5. les itinéraires sont classés selon le critère demandé.

Toute valeur affichée provient d'une réponse de service Web. Lorsqu'une
station déclare ses données insuffisantes, l'itinéraire est marqué « non
garanti » ou « indéterminé » plutôt que complété par une valeur arbitraire.
"""
from __future__ import annotations

import statistics
import time
from dataclasses import dataclass
from typing import Any, Optional

from app.adaptateurs import fabrique
from app.adaptateurs.base import AdaptateurStation
from app.core import clock
from app.core.config import REGLES
from app.core.errors import ErreurStation, ItineraireIntrouvable, RequeteInvalide
from app.modele.commun import ETATS_RESERVABLES, Louage
from app.modele.itineraire import (
    CONFORTABLE,
    ESTIME,
    INDETERMINEE,
    INFAISABLE,
    JUSTE,
    NON_GARANTI,
    RANG_GARANTIE,
    RESERVABLE,
    Correspondance,
    Itineraire,
    Segment,
)
from app.services import graphe as module_graphe

#: Critères de classement proposés aux voyageurs.
TRIS = ("EQUILIBRE", "RAPIDE", "ECONOMIQUE", "ATTENTE", "DIRECT")

#: Nombre de départs passés examinés pour estimer une durée de remplissage.
HISTORIQUE_POUR_REMPLISSAGE = 40

#: Qualité annoncée pour une estimation de correspondance, avec le même
#: vocabulaire que les stations.
QUALITE_SUFFISANTE = "SUFFISANTE"
QUALITE_FAIBLE = "FAIBLE"

#: Au-delà de ce nombre de départs observés, l'estimation de l'attente du
#: louage suivant n'est plus qualifiée de faible.
OBSERVATIONS_SUFFISANTES = 8


@dataclass(frozen=True)
class RemplissageObserve:
    """Durées de remplissage réellement mesurées par une station.

    La médiane sert d'estimation, les quartiles d'encadrement, et le nombre
    d'observations décide de la qualité annoncée. Rien n'est extrapolé : une
    station qui n'a pas assez de départs derrière elle ne produit pas cette
    structure du tout.
    """

    mediane: float
    bas: float
    haut: float
    observations: int

    @property
    def qualite(self) -> str:
        return (QUALITE_SUFFISANTE if self.observations >= OBSERVATIONS_SUFFISANTES
                else QUALITE_FAIBLE)


def _remplissage_observe(durees: list[float]) -> RemplissageObserve:
    """Médiane et quartiles des durées observées, sans aucun lissage."""
    if len(durees) >= 4:
        bas, _, haut = statistics.quantiles(durees, n=4)
    else:
        bas, haut = durees[0], durees[-1]
    return RemplissageObserve(mediane=round(statistics.median(durees), 1),
                              bas=round(bas, 1), haut=round(haut, 1),
                              observations=len(durees))


class _Contexte:
    """Mémoire d'une recherche : évite de rappeler deux fois le même service.

    Une recherche touche quelques couples (station, destination) ; sans ce
    cache, un itinéraire à correspondance interrogerait plusieurs fois les
    mêmes louages. Le cache ne vit que le temps de la recherche : aucune
    donnée de station n'est conservée au-delà.
    """

    def __init__(self, correlation_id: Optional[str]) -> None:
        self.correlation_id = correlation_id
        self._louages: dict[tuple[str, str], list[Louage]] = {}
        self._estimations: dict[str, Any] = {}
        self._remplissages: dict[tuple[str, str], Optional[float]] = {}
        self.echecs: dict[str, str] = {}

    def louages(self, adaptateur: AdaptateurStation,
                destination: str) -> list[Louage]:
        cle = (adaptateur.station_id, destination)
        if cle not in self._louages:
            try:
                self._louages[cle] = adaptateur.louages(
                    destination=destination, actifs_seulement=True,
                    correlation_id=self.correlation_id)
            except ErreurStation as erreur:
                self.echecs[adaptateur.station_id] = (
                    f"{erreur.cause} : {erreur.message}")
                self._louages[cle] = []
        return self._louages[cle]

    def estimation(self, adaptateur: AdaptateurStation, louage_id: str) -> Any:
        if louage_id not in self._estimations:
            try:
                self._estimations[louage_id] = adaptateur.estimation(
                    louage_id, correlation_id=self.correlation_id)
            except ErreurStation as erreur:
                self.echecs[adaptateur.station_id] = (
                    f"{erreur.cause} : {erreur.message}")
                self._estimations[louage_id] = None
        return self._estimations[louage_id]

    def duree_remplissage_observee(self, adaptateur: AdaptateurStation,
                                   destination: str
                                   ) -> Optional["RemplissageObserve"]:
        """Durée de remplissage observée par la station, avec sa dispersion.

        Utilisée pour la correspondance : si le louage en cours de remplissage
        est parti avant l'arrivée du voyageur, l'attente du suivant est
        estimée par ce que la station a réellement mesuré sur ses départs
        passés. L'intervalle vient des mêmes observations (quartiles), de
        sorte que la valeur annoncée et son encadrement décrivent bien le
        même louage. Sans observation, la méthode retourne ``None`` et la
        correspondance est déclarée indéterminée.
        """
        cle = (adaptateur.station_id, destination)
        if cle in self._remplissages:
            return self._remplissages[cle]
        try:
            departs = adaptateur.historique_departs(
                destination=destination, limite=HISTORIQUE_POUR_REMPLISSAGE,
                correlation_id=self.correlation_id)
        except ErreurStation as erreur:
            self.echecs[adaptateur.station_id] = (
                f"{erreur.cause} : {erreur.message}")
            self._remplissages[cle] = None
            return None
        durees = sorted(d.duree_remplissage_minutes for d in departs
                        if d.duree_remplissage_minutes is not None
                        and d.duree_remplissage_minutes > 0)
        self._remplissages[cle] = (_remplissage_observe(durees)
                                   if len(durees) >= 3 else None)
        return self._remplissages[cle]


# --------------------------------------------------------------------------- #
# Construction d'un segment
# --------------------------------------------------------------------------- #
def _meilleur_louage(louages: list[Louage], nb_places: int
                     ) -> tuple[Optional[Louage], Optional[Louage]]:
    """Louage réservable pour ``nb_places``, et tête de file à défaut.

    Le premier de la file est privilégié : c'est celui qui partira le plus
    tôt. La tête de file sert de référence d'estimation lorsqu'aucun louage
    n'a assez de places libres.
    """
    en_remplissage = sorted(
        (l for l in louages if l.etat in ETATS_RESERVABLES),
        key=lambda l: l.position_file)
    reservable = next(
        (l for l in en_remplissage
         if l.disponibilite.places_reservables_en_ligne >= nb_places), None)
    tete = en_remplissage[0] if en_remplissage else None
    return reservable, tete


def _segment(rang: int, arete: module_graphe.Arete, nb_places: int,
             contexte: _Contexte) -> Segment:
    """Construit un segment en interrogeant la station qui le propose."""
    trajet = arete.trajet
    adaptateur = fabrique.pour_station(trajet.station_id)
    segment = Segment(
        rang=rang,
        station_id=trajet.station_id,
        protocole=adaptateur.protocole,
        ville_depart=trajet.ville_depart,
        ville_arrivee=trajet.ville_arrivee,
        duree_minutes=trajet.duree_minutes,
        distance_km=trajet.distance_km,
        tarif_dt=trajet.tarif_dt,
        garantie=NON_GARANTI,
        louages_en_file=trajet.louages_en_file,
    )

    louages = contexte.louages(adaptateur, trajet.ville_arrivee)
    reservable, tete = _meilleur_louage(louages, nb_places)
    reference = reservable or tete
    if reference is None:
        segment.explication_estimation = (
            f"Aucun louage en remplissage vers {trajet.ville_arrivee} "
            f"à la station de {trajet.station_id} au moment de la recherche.")
        return segment

    segment.louage_id = reference.id
    segment.immatriculation = reference.immatriculation
    segment.etat_louage = reference.etat
    segment.disponibilite = reference.disponibilite
    segment.places_reservables = reference.disponibilite.places_reservables_en_ligne

    estimation = contexte.estimation(adaptateur, reference.id)
    if estimation is not None:
        Segment.depuis_estimation(segment, estimation)

    if reservable is not None:
        segment.garantie = RESERVABLE
    elif segment.attente_minutes is not None:
        segment.garantie = ESTIME
    else:
        segment.garantie = NON_GARANTI
    return segment


# --------------------------------------------------------------------------- #
# Faisabilité d'une correspondance
# --------------------------------------------------------------------------- #
def _correspondance(premier: Segment, second: Segment,
                    contexte: _Contexte) -> Correspondance:
    """Évalue la jonction entre deux segments, marge de sécurité comprise."""
    ville = premier.ville_arrivee
    base = dict(ville=ville, station_arrivee=premier.station_id,
                station_depart=second.station_id)

    if premier.attente_minutes is None or second.attente_minutes is None:
        return Correspondance(
            **base, marge_minutes=None, faisabilite=INDETERMINEE,
            explication=(
                "Impossible de vérifier la correspondance : "
                + ("la station de départ n'a pas d'estimation exploitable. "
                   if premier.attente_minutes is None else "")
                + ("la station de correspondance n'a pas d'estimation "
                   "exploitable." if second.attente_minutes is None else "")
            ).strip())

    arrivee_minutes = premier.attente_minutes + premier.duree_minutes
    marge = second.attente_minutes - arrivee_minutes

    if marge >= REGLES.marge_correspondance_confort_minutes:
        return Correspondance(
            **base, marge_minutes=round(marge, 1), faisabilite=CONFORTABLE,
            explication=(
                f"Arrivée à {ville} estimée dans {arrivee_minutes:.0f} min ; "
                f"le louage en remplissage vers {second.ville_arrivee} part "
                f"dans {second.attente_minutes:.0f} min, soit une marge de "
                f"{marge:.0f} min."))

    if marge >= REGLES.marge_correspondance_min_minutes:
        return Correspondance(
            **base, marge_minutes=round(marge, 1), faisabilite=JUSTE,
            explication=(
                f"Correspondance possible mais serrée : marge de "
                f"{marge:.0f} min, pour un minimum requis de "
                f"{REGLES.marge_correspondance_min_minutes:.0f} min."))

    # Le louage actuellement en remplissage sera parti : le voyageur prendra
    # le suivant, dont l'attente est estimée par les départs déjà observés.
    adaptateur = fabrique.pour_station(second.station_id)
    remplissage = contexte.duree_remplissage_observee(
        adaptateur, second.ville_arrivee)
    if remplissage is None:
        return Correspondance(
            **base, marge_minutes=round(marge, 1), faisabilite=INDETERMINEE,
            explication=(
                f"Le louage en remplissage vers {second.ville_arrivee} sera "
                f"probablement parti à l'arrivée, et la station de {ville} "
                f"n'a pas assez de départs observés pour estimer l'attente du "
                f"suivant."))

    attente_suivant = remplissage.mediane
    if attente_suivant > REGLES.attente_correspondance_max_minutes:
        return Correspondance(
            **base, marge_minutes=round(marge, 1), faisabilite=INFAISABLE,
            explication=(
                f"Attente du louage suivant estimée à "
                f"{attente_suivant:.0f} min à {ville}, au-delà du maximum "
                f"accepté de {REGLES.attente_correspondance_max_minutes:.0f} "
                f"min."))

    # L'attente de ce segment ne vient plus de l'estimation que la station
    # publie pour le louage en cours — il sera parti. Elle est reconstruite
    # sur les départs observés, et son encadrement doit l'être aussi : sinon
    # la valeur annoncée tomberait hors de son propre intervalle.
    second.attente_minutes = round(arrivee_minutes + attente_suivant, 1)
    second.attente_min_minutes = round(arrivee_minutes + remplissage.bas, 1)
    second.attente_max_minutes = round(arrivee_minutes + remplissage.haut, 1)
    second.qualite_estimation = remplissage.qualite
    second.estimation_du_louage_suivant = True
    second.explication_estimation = (
        f"Le louage en cours de remplissage sera parti avant l'arrivée du "
        f"voyageur. L'attente annoncée court depuis maintenant : "
        f"{arrivee_minutes:.0f} min pour atteindre {ville}, puis environ "
        f"{attente_suivant:.0f} min pour le louage suivant (médiane de "
        f"{remplissage.observations} départ(s) observé(s) par la station de "
        f"{second.station_id} vers {second.ville_arrivee}).")
    return Correspondance(
        **base, marge_minutes=round(attente_suivant, 1), faisabilite=JUSTE,
        explication=(
            f"Le louage en remplissage partira avant l'arrivée ; le suivant "
            f"demande environ {attente_suivant:.0f} min d'attente à {ville} "
            f"(médiane observée)."))


# --------------------------------------------------------------------------- #
# Assemblage d'un itinéraire
# --------------------------------------------------------------------------- #
def _assembler(identifiant: str, chemin: list[module_graphe.Arete],
               nb_places: int, contexte: _Contexte) -> Optional[Itineraire]:
    segments = [_segment(rang, arete, nb_places, contexte)
                for rang, arete in enumerate(chemin, start=1)]

    correspondance: Optional[Correspondance] = None
    avertissements: list[str] = []
    if len(segments) == 2:
        correspondance = _correspondance(segments[0], segments[1], contexte)
        if correspondance.faisabilite == INFAISABLE:
            return None
        if correspondance.faisabilite == JUSTE:
            avertissements.append(
                "Correspondance serrée : " + correspondance.explication)
        elif correspondance.faisabilite == INDETERMINEE:
            avertissements.append(
                "Correspondance non vérifiable : " + correspondance.explication)

    garantie = max((s.garantie for s in segments),
                   key=lambda g: RANG_GARANTIE[g])
    reservable_integralement = all(s.reservable for s in segments)

    attente_initiale = segments[0].attente_minutes
    duree_trajet = sum(s.duree_minutes for s in segments)
    if any(s.attente_minutes is None for s in segments):
        duree_totale = None
    elif len(segments) == 1:
        duree_totale = round(segments[0].attente_minutes + duree_trajet, 1)
    else:
        # Le second segment porte l'attente cumulée depuis l'instant présent.
        duree_totale = round(segments[1].attente_minutes
                             + segments[1].duree_minutes, 1)

    for segment in segments:
        if segment.garantie == ESTIME:
            avertissements.append(
                f"Segment {segment.ville_depart} → {segment.ville_arrivee} : "
                f"aucune place disponible immédiatement pour "
                f"{nb_places} voyageur(s) ; départ estimé par la station.")
        elif segment.garantie == NON_GARANTI:
            avertissements.append(
                f"Segment {segment.ville_depart} → {segment.ville_arrivee} : "
                f"ni place disponible, ni estimation exploitable "
                f"({segment.explication_estimation or 'données insuffisantes'}).")

    return Itineraire(
        id=identifiant,
        ville_depart=segments[0].ville_depart,
        ville_arrivee=segments[-1].ville_arrivee,
        type="DIRECT" if len(segments) == 1 else "COMPOSE",
        segments=segments,
        garantie=garantie,
        tarif_total_dt=round(sum(s.tarif_dt for s in segments) * nb_places, 3),
        duree_trajet_minutes=duree_trajet,
        distance_totale_km=round(sum(s.distance_km for s in segments), 2),
        nb_correspondances=len(segments) - 1,
        correspondance=correspondance,
        places_demandees=nb_places,
        attente_initiale_minutes=attente_initiale,
        duree_totale_minutes=duree_totale,
        reservable_integralement=reservable_integralement,
        avertissements=avertissements,
    )


# --------------------------------------------------------------------------- #
# Classement
# --------------------------------------------------------------------------- #
_INFINI = float("inf")


def _cle_tri(itineraire: Itineraire, tri: str) -> tuple:
    duree = itineraire.duree_totale_minutes
    duree = _INFINI if duree is None else duree
    attente = itineraire.attente_initiale_minutes
    attente = _INFINI if attente is None else attente
    rang = RANG_GARANTIE[itineraire.garantie]
    if tri == "RAPIDE":
        return (duree, rang, itineraire.tarif_total_dt)
    if tri == "ECONOMIQUE":
        return (itineraire.tarif_total_dt, rang, duree)
    if tri == "ATTENTE":
        return (attente, rang, duree)
    if tri == "DIRECT":
        return (itineraire.nb_correspondances, rang, duree)
    # EQUILIBRE : la sûreté d'abord, puis la simplicité, puis la durée.
    return (rang, itineraire.nb_correspondances, duree,
            itineraire.tarif_total_dt)


def classer(itineraires: list[Itineraire], tri: str = "EQUILIBRE"
            ) -> list[Itineraire]:
    if tri not in TRIS:
        raise RequeteInvalide(
            f"Critère de tri « {tri} » inconnu.", {"tris_valides": list(TRIS)})
    return sorted(itineraires, key=lambda i: _cle_tri(i, tri))


# --------------------------------------------------------------------------- #
# Recherche
# --------------------------------------------------------------------------- #
def rechercher(ville_depart: str, ville_arrivee: str, nb_places: int = 1,
               tri: str = "EQUILIBRE",
               inclure_non_garantis: bool = True,
               correlation_id: Optional[str] = None,
               rafraichir: bool = False) -> dict[str, Any]:
    """Cherche les itinéraires possibles entre deux villes."""
    if nb_places < 1 or nb_places > REGLES.places_max_par_demande:
        raise RequeteInvalide(
            f"Nombre de places invalide : entre 1 et "
            f"{REGLES.places_max_par_demande}.", {"nb_places": nb_places})
    if tri not in TRIS:
        raise RequeteInvalide(
            f"Critère de tri « {tri} » inconnu.", {"tris_valides": list(TRIS)})

    depart_chrono = time.perf_counter()
    reseau = module_graphe.obtenir(correlation_id=correlation_id,
                                   rafraichir=rafraichir)
    origine = reseau.normaliser(ville_depart)
    destination = reseau.normaliser(ville_arrivee)

    if origine is None:
        raise ItineraireIntrouvable(
            f"Aucune station partenaire ne dessert de départ depuis "
            f"« {ville_depart} ».",
            {"villes_connues": sorted(reseau.villes),
             "stations_en_echec": reseau.stations_en_echec})
    if destination is None:
        raise ItineraireIntrouvable(
            f"« {ville_arrivee} » n'apparaît dans aucun trajet publié par les "
            f"stations partenaires.",
            {"villes_connues": sorted(reseau.villes),
             "stations_en_echec": reseau.stations_en_echec})
    if origine == destination:
        raise RequeteInvalide(
            "La ville de départ et la ville d'arrivée sont identiques.")

    contexte = _Contexte(correlation_id)
    chemins = reseau.chemins(origine, destination)

    itineraires: list[Itineraire] = []
    for index, chemin in enumerate(chemins, start=1):
        itineraire = _assembler(f"it-{index}", chemin, nb_places, contexte)
        if itineraire is not None:
            itineraires.append(itineraire)

    ecartes_non_garantis = 0
    if not inclure_non_garantis:
        avant = len(itineraires)
        itineraires = [i for i in itineraires if i.garantie != NON_GARANTI]
        ecartes_non_garantis = avant - len(itineraires)

    itineraires = classer(itineraires, tri)[:REGLES.resultats_max]
    duree_ms = (time.perf_counter() - depart_chrono) * 1000

    diagnostic = _diagnostic(reseau, origine, destination, itineraires,
                             chemins, contexte, ecartes_non_garantis)
    resultat = {
        "recherche": {
            "ville_depart": origine,
            "ville_arrivee": destination,
            "nb_places": nb_places,
            "tri": tri,
            "correlation_id": correlation_id,
            "horodatage": clock.iso(),
            "duree_ms": round(duree_ms, 2),
        },
        "itineraires": [i.dict() for i in itineraires],
        "nb_itineraires": len(itineraires),
        "nb_directs": sum(1 for i in itineraires if i.type == "DIRECT"),
        "nb_composes": sum(1 for i in itineraires if i.type == "COMPOSE"),
        "reservables": sum(1 for i in itineraires if i.reservable_integralement),
        "diagnostic": diagnostic,
        "reseau": {
            "construit_le": reseau.construit_le,
            "nb_villes": len(reseau.villes),
            "nb_trajets": reseau.nb_aretes(),
            "stations_interrogees": reseau.stations_interrogees,
            "stations_en_echec": {**reseau.stations_en_echec, **contexte.echecs},
            "correspondances_max": REGLES.correspondances_max,
        },
    }
    _tracer(resultat)
    return resultat


def _diagnostic(reseau: module_graphe.Graphe, origine: str, destination: str,
                itineraires: list[Itineraire], chemins: list[list],
                contexte: _Contexte, ecartes: int) -> dict[str, Any]:
    """Explique le résultat, y compris et surtout quand il est vide."""
    if itineraires:
        return {
            "satisfaite": True,
            "message": (
                f"{len(itineraires)} itinéraire(s) trouvé(s) de {origine} à "
                f"{destination}."),
            "chemins_examines": len(chemins),
            "itineraires_ecartes_non_garantis": ecartes,
        }

    distances = reseau.distances_en_segments(origine)
    if destination not in distances:
        motif = "AUCUNE_OFFRE"
        message = (
            f"Aucune suite de trajets publiés ne relie {origine} à "
            f"{destination} : la liaison n'existe pas dans le réseau des "
            f"stations partenaires.")
    elif distances[destination] > REGLES.correspondances_max + 1:
        motif = "TROP_DE_CORRESPONDANCES"
        message = (
            f"{destination} est accessible depuis {origine} en "
            f"{distances[destination]} segments, alors que la plateforme "
            f"n'en compose que {REGLES.correspondances_max + 1} au maximum.")
    elif chemins:
        motif = "COMPLET"
        message = (
            f"{len(chemins)} itinéraire(s) existent de {origine} à "
            f"{destination}, mais aucun n'est praticable actuellement : "
            f"places insuffisantes ou correspondance infaisable.")
    else:
        motif = "AUCUNE_OFFRE"
        message = (
            f"Aucun itinéraire exploitable de {origine} à {destination} au "
            f"moment de la recherche.")

    if reseau.stations_en_echec or contexte.echecs:
        message += (" Attention : certaines stations n'ont pas répondu, le "
                    "réseau examiné est donc incomplet.")
    return {
        "satisfaite": False,
        "motif": motif,
        "message": message,
        "chemins_examines": len(chemins),
        "itineraires_ecartes_non_garantis": ecartes,
        "villes_atteignables": sorted(
            reseau.villes_atteignables(origine)),
    }


def _tracer(resultat: dict[str, Any]) -> None:
    """Consigne la recherche et, si elle a échoué, l'intention non satisfaite.

    L'analyse de la demande se fait sur des recherches réelles : la plateforme
    sait ce que les voyageurs ont cherché, y compris ce qu'elle n'a pas pu
    leur offrir.
    """
    from app.services import demande  # import tardif : évite un cycle

    demande.enregistrer_recherche(resultat)
