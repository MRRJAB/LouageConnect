# -*- coding: utf-8 -*-
"""Consultation agrégée des stations partenaires.

La plateforme n'héberge aucune de ces données : chaque réponse est composée à
partir d'appels aux services Web des stations. L'agrégation apporte ce qu'une
station seule ne peut pas donner — une vue du réseau entier — tout en citant
systématiquement la station d'origine de chaque information.

Quand une station ne répond pas, sa part est absente et l'échec est signalé
dans ``stations_en_echec`` : la vue est alors explicitement partielle, jamais
complétée par des valeurs de remplacement.
"""
from __future__ import annotations

import time
from typing import Any, Optional

from app.adaptateurs import fabrique
from app.core import clock
from app.core.errors import ErreurStation, RessourceIntrouvable
from app.modele.commun import ETATS_RESERVABLES
from app.services import graphe as module_graphe


def _echec(erreur: ErreurStation) -> str:
    return f"{erreur.cause} : {erreur.message}"


# --------------------------------------------------------------------------- #
# Santé et contrats
# --------------------------------------------------------------------------- #
def sante_stations(correlation_id: Optional[str] = None) -> dict[str, Any]:
    """Interroge l'opération « santé » de chaque station partenaire."""
    stations: list[dict[str, Any]] = []
    joignables = 0
    for adaptateur in fabrique.toutes(actives_seulement=False):
        depart = time.perf_counter()
        try:
            sante = adaptateur.sante(correlation_id=correlation_id)
            sante.duree_appel_ms = round((time.perf_counter() - depart) * 1000, 2)
            joignables += 1
            stations.append({**sante.dict(),
                             "disjoncteur": adaptateur.disjoncteur.etat()})
        except ErreurStation as erreur:
            degradee = adaptateur.sante_degradee(
                erreur, round((time.perf_counter() - depart) * 1000, 2))
            stations.append({**degradee.dict(),
                             "disjoncteur": adaptateur.disjoncteur.etat()})
    return {
        "horodatage": clock.iso(),
        "stations_declarees": len(stations),
        "stations_joignables": joignables,
        "degradee": joignables < len(stations),
        "stations": stations,
    }


def contrats(correlation_id: Optional[str] = None) -> dict[str, Any]:
    """Contrats de service réellement publiés par les stations.

    Le document est téléchargé pour prouver qu'il existe à l'adresse
    annoncée ; seules sa taille et ses premières lignes sont retournées, le
    document complet restant accessible à son adresse.
    """
    resultats = []
    for adaptateur in fabrique.toutes(actives_seulement=False):
        entree = adaptateur.contrat()
        try:
            type_contenu, document = adaptateur.telecharger_contrat()
            entree.update({
                "publie": True,
                "type_contenu": type_contenu,
                "taille_octets": len(document.encode("utf-8")),
                "extrait": document[:600],
            })
        except ErreurStation as erreur:
            entree.update({"publie": False, "erreur": _echec(erreur)})
        resultats.append(entree)
    return {"horodatage": clock.iso(), "contrats": resultats}


# --------------------------------------------------------------------------- #
# Réseau
# --------------------------------------------------------------------------- #
def reseau(correlation_id: Optional[str] = None,
           rafraichir: bool = False) -> dict[str, Any]:
    """Vue du réseau : villes et liaisons publiées par les stations."""
    graphe = module_graphe.obtenir(correlation_id=correlation_id,
                                   rafraichir=rafraichir)
    resume = graphe.resume()
    resume["liaisons_par_ville"] = {
        ville: sorted(a.arrivee for a in graphe.aretes_depuis(ville))
        for ville in sorted(graphe.villes) if graphe.aretes_depuis(ville)
    }
    resume["villes_de_depart"] = sorted(
        v for v in graphe.villes if graphe.aretes_depuis(v))
    return resume


def destinations_depuis(ville: str,
                        correlation_id: Optional[str] = None) -> dict[str, Any]:
    """Destinations joignables depuis une ville, directes ou avec une correspondance."""
    graphe = module_graphe.obtenir(correlation_id=correlation_id)
    origine = graphe.normaliser(ville)
    if origine is None:
        raise RessourceIntrouvable(
            f"Aucune liaison connue au départ de « {ville} ».",
            {"villes_connues": sorted(graphe.villes)})
    atteignables = graphe.villes_atteignables(origine)
    directes = {a.arrivee: a for a in graphe.aretes_depuis(origine)}
    return {
        "ville_depart": origine,
        "horodatage": clock.iso(),
        "destinations": [
            {
                "ville": destination,
                "segments": segments,
                "direct": destination in directes,
                "station_depart": (directes[destination].station_id
                                   if destination in directes else None),
                "duree_minutes": (directes[destination].trajet.duree_minutes
                                  if destination in directes else None),
                "tarif_dt": (directes[destination].trajet.tarif_dt
                             if destination in directes else None),
            }
            for destination, segments in sorted(atteignables.items())
        ],
        "stations_en_echec": graphe.stations_en_echec,
    }


# --------------------------------------------------------------------------- #
# Files d'attente, louages, tarifs
# --------------------------------------------------------------------------- #
def files_attente(station_id: Optional[str] = None,
                  destination: Optional[str] = None,
                  correlation_id: Optional[str] = None) -> dict[str, Any]:
    """Ordre de départ de chaque destination, pour une ou toutes les stations."""
    adaptateurs = ([fabrique.pour_station(station_id)] if station_id
                   else fabrique.toutes())
    files: list[dict[str, Any]] = []
    echecs: dict[str, str] = {}
    for adaptateur in adaptateurs:
        try:
            for file in adaptateur.files_attente(destination=destination,
                                                 correlation_id=correlation_id):
                donnees = file.dict()
                donnees["protocole"] = adaptateur.protocole
                donnees["places_libres_totales"] = sum(
                    e.places_libres for e in file.file)
                donnees["louages_en_file"] = len(file.file)
                files.append(donnees)
        except ErreurStation as erreur:
            echecs[adaptateur.station_id] = _echec(erreur)
    return {
        "horodatage": clock.iso(),
        "nb_files": len(files),
        "files": sorted(files, key=lambda f: (f["station_id"], f["destination"])),
        "stations_en_echec": echecs,
    }


def louages(station_id: Optional[str] = None,
            destination: Optional[str] = None,
            reservables_seulement: bool = False,
            correlation_id: Optional[str] = None) -> dict[str, Any]:
    """Louages actifs des stations, éventuellement filtrés."""
    adaptateurs = ([fabrique.pour_station(station_id)] if station_id
                   else fabrique.toutes())
    resultats: list[dict[str, Any]] = []
    echecs: dict[str, str] = {}
    for adaptateur in adaptateurs:
        try:
            for louage in adaptateur.louages(destination=destination,
                                             actifs_seulement=True,
                                             correlation_id=correlation_id):
                if reservables_seulement and (
                        louage.etat not in ETATS_RESERVABLES
                        or louage.disponibilite.places_reservables_en_ligne < 1):
                    continue
                donnees = louage.dict()
                donnees["protocole"] = adaptateur.protocole
                donnees["places_reservables_en_ligne"] = (
                    louage.disponibilite.places_reservables_en_ligne)
                resultats.append(donnees)
        except ErreurStation as erreur:
            echecs[adaptateur.station_id] = _echec(erreur)
    return {
        "horodatage": clock.iso(),
        "nb_louages": len(resultats),
        "louages": sorted(resultats, key=lambda l: (l["station_id"],
                                                    l["destination"],
                                                    l["position_file"])),
        "stations_en_echec": echecs,
    }


def tarifs(station_id: Optional[str] = None,
           correlation_id: Optional[str] = None) -> dict[str, Any]:
    """Tarifs publiés, y compris le cumul des correspondances d'une liaison."""
    adaptateurs = ([fabrique.pour_station(station_id)] if station_id
                   else fabrique.toutes())
    directs: list[dict[str, Any]] = []
    echecs: dict[str, str] = {}
    for adaptateur in adaptateurs:
        try:
            for tarif in adaptateur.tarifs(correlation_id=correlation_id):
                directs.append({**tarif.dict(), "protocole": adaptateur.protocole,
                                "type": "DIRECT"})
        except ErreurStation as erreur:
            echecs[adaptateur.station_id] = _echec(erreur)

    # Tarifs composés : somme des segments, calculée depuis les tarifs publiés.
    composes: list[dict[str, Any]] = []
    if station_id is None and not echecs:
        graphe = module_graphe.obtenir(correlation_id=correlation_id)
        for origine in sorted(graphe.villes):
            for destination in sorted(graphe.villes):
                if origine == destination:
                    continue
                if any(a.arrivee == destination
                       for a in graphe.aretes_depuis(origine)):
                    continue  # déjà couvert par un tarif direct
                for chemin in graphe.chemins(origine, destination):
                    if len(chemin) < 2:
                        continue
                    composes.append({
                        "ville_depart": origine,
                        "ville_arrivee": destination,
                        "type": "COMPOSE",
                        "devise": "TND",
                        "tarif_dt": round(sum(a.trajet.tarif_dt
                                              for a in chemin), 3),
                        "duree_minutes": sum(a.trajet.duree_minutes
                                             for a in chemin),
                        "distance_km": round(sum(a.trajet.distance_km
                                                 for a in chemin), 2),
                        "segments": [
                            {"station_id": a.station_id,
                             "ville_depart": a.depart,
                             "ville_arrivee": a.arrivee,
                             "tarif_dt": a.trajet.tarif_dt}
                            for a in chemin],
                    })
                    break
    return {
        "horodatage": clock.iso(),
        "tarifs_directs": sorted(directs, key=lambda t: (t["ville_depart"],
                                                         t["ville_arrivee"])),
        "tarifs_composes": composes,
        "note": ("Les tarifs composés sont la somme des tarifs publiés par "
                 "les stations ; la plateforme n'applique aucun supplément."),
        "stations_en_echec": echecs,
    }


# --------------------------------------------------------------------------- #
# Estimations et départs
# --------------------------------------------------------------------------- #
def estimation(louage_id: str,
               correlation_id: Optional[str] = None) -> dict[str, Any]:
    """Estimation d'attente d'un louage, calculée par sa station."""
    adaptateur, _ = fabrique.pour_identifiant(louage_id)
    estimation_station = adaptateur.estimation(louage_id,
                                               correlation_id=correlation_id)
    donnees = estimation_station.dict()
    donnees.update({
        "station_id": adaptateur.station_id,
        "protocole": adaptateur.protocole,
        "exploitable": estimation_station.exploitable,
        "calculee_par": ("la station elle-même, à partir de ses propres "
                         "observations d'arrivées"),
    })
    return donnees


def estimations_destination(destination: str,
                            correlation_id: Optional[str] = None
                            ) -> dict[str, Any]:
    """Estimations de toutes les stations desservant une destination."""
    resultats: list[dict[str, Any]] = []
    echecs: dict[str, str] = {}
    for adaptateur in fabrique.toutes():
        try:
            louages_station = adaptateur.louages(
                destination=destination, actifs_seulement=True,
                correlation_id=correlation_id)
        except ErreurStation as erreur:
            echecs[adaptateur.station_id] = _echec(erreur)
            continue
        for louage in louages_station:
            if louage.etat not in ETATS_RESERVABLES:
                continue
            try:
                estimation_station = adaptateur.estimation(
                    louage.id, correlation_id=correlation_id)
            except ErreurStation as erreur:
                echecs[adaptateur.station_id] = _echec(erreur)
                continue
            resultats.append({
                **estimation_station.dict(),
                "station_id": adaptateur.station_id,
                "protocole": adaptateur.protocole,
                "ville_depart": louage.ville_depart,
                "etat_louage": louage.etat,
                "places_reservables_en_ligne":
                    louage.disponibilite.places_reservables_en_ligne,
                "exploitable": estimation_station.exploitable,
            })
    exploitables = [e for e in resultats if e["exploitable"]]
    return {
        "destination": destination,
        "horodatage": clock.iso(),
        "estimations": resultats,
        "meilleure_attente_minutes": (
            min(e["minutes_estimees"] for e in exploitables)
            if exploitables else None),
        "exploitables": len(exploitables),
        "note": ("Aucune estimation n'est produite par la plateforme : elles "
                 "proviennent des stations, qui indiquent elles-mêmes la "
                 "qualité de leurs données."),
        "stations_en_echec": echecs,
    }


def departs(station_id: Optional[str] = None,
            destination: Optional[str] = None, limite: int = 50,
            correlation_id: Optional[str] = None) -> dict[str, Any]:
    """Historique des départs des stations : base factuelle des comparaisons."""
    adaptateurs = ([fabrique.pour_station(station_id)] if station_id
                   else fabrique.toutes())
    lignes: list[dict[str, Any]] = []
    echecs: dict[str, str] = {}
    for adaptateur in adaptateurs:
        try:
            for depart in adaptateur.historique_departs(
                    destination=destination, limite=limite,
                    correlation_id=correlation_id):
                lignes.append({**depart.dict(),
                               "protocole": adaptateur.protocole})
        except ErreurStation as erreur:
            echecs[adaptateur.station_id] = _echec(erreur)
    lignes.sort(key=lambda d: d["depart_le"], reverse=True)

    with_duree = [d["duree_remplissage_minutes"] for d in lignes
                  if d["duree_remplissage_minutes"] is not None]
    occupations = [d["taux_occupation"] for d in lignes]
    return {
        "horodatage": clock.iso(),
        "nb_departs": len(lignes),
        "departs": lignes[:limite],
        "indicateurs": {
            "duree_remplissage_moyenne_minutes": (
                round(sum(with_duree) / len(with_duree), 1)
                if with_duree else None),
            "taux_occupation_moyen": (
                round(sum(occupations) / len(occupations), 3)
                if occupations else None),
            "observations": len(lignes),
            "methode": "Moyennes des départs renvoyés par les stations.",
        } if lignes else {"observations": 0,
                          "message": "Aucun départ observé."},
        "stations_en_echec": echecs,
    }
