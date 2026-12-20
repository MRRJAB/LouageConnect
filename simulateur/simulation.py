# -*- coding: utf-8 -*-
"""Simulateur d'activité des stations, par les services Web réels.

Le simulateur joue une journée de station en temps accéléré : des voyageurs se
présentent aux guichets, les louages se remplissent puis partent, arrivent, et
une partie de la demande passe par LouageConnect. Chaque geste est un appel au
service Web concerné — guichet, départ, arrivée, réservation en ligne. Rien
n'est écrit dans les bases, rien n'est inventé.

Son intérêt n'est pas de « faire joli » : sans activité réelle, les stations
n'ont aucune observation, donc aucune estimation d'attente et aucune
statistique de remplissage. Le simulateur produit ces observations, que les
stations calculent ensuite elles-mêmes.

Le temps est simulé par les horloges des services : la plateforme règle la
sienne et propage le réglage aux stations par leurs propres opérations
d'administration.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import subprocess
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from simulateur.clients import BancEssai, EchecService

RACINE = Path(__file__).resolve().parent
PROJET = RACINE.parent
DOSSIER_RESULTATS = RACINE / "resultats"

PRENOMS = ("Amine", "Sarra", "Mehdi", "Ines", "Khaled", "Rania", "Youssef",
           "Nour", "Hichem", "Leila", "Bilel", "Sana", "Tarek", "Dorra",
           "Walid", "Mariem", "Chokri", "Imen", "Fares", "Olfa")
NOMS = ("Ben Salah", "Trabelsi", "Jebali", "Mahfoudh", "Gharbi", "Dridi",
        "Chaabane", "Bouzid", "Hammami", "Mejri", "Laabidi", "Sassi")

ETATS_ACCUEILLANTS = ("EN_REMPLISSAGE", "PRESQUE_COMPLET")

# --------------------------------------------------------------------------- #
# Profils de fréquentation
# --------------------------------------------------------------------------- #
# Un profil ne change que le volume de la demande et sa répartition dans la
# journée : aucun comportement de service n'en dépend. « facteurs » donne,
# pour chaque heure simulée, le multiplicateur appliqué au nombre d'arrivées.
# Les heures absentes valent 1,0. C'est ainsi que se distinguent une heure
# de pointe et une heure creuse : par le nombre de voyageurs qui se
# présentent, pas par une règle cachée.
HEURES_POINTE = (6, 7, 8, 16, 17, 18)
HEURES_CREUSES = (0, 1, 2, 3, 4, 5, 13, 14, 22, 23)

PROFILS: dict[str, dict[str, Any]] = {
    "journee-normale": {
        "libelle": "Journée ordinaire : deux pointes, un creux l'après-midi.",
        "facteur_base": 1.0,
        "facteur_pointe": 2.0,
        "facteur_creux": 0.4,
        "part_en_ligne": 0.35,
    },
    "heure-pointe": {
        "libelle": "Heure de pointe continue : la demande sature les files.",
        "facteur_base": 2.0,
        "facteur_pointe": 2.5,
        "facteur_creux": 1.5,
        "part_en_ligne": 0.45,
    },
    "forte-demande": {
        "libelle": "Forte demande toute la journée, en ligne comme au guichet.",
        "facteur_base": 3.0,
        "facteur_pointe": 3.5,
        "facteur_creux": 2.0,
        "part_en_ligne": 0.5,
    },
    "faible-demande": {
        "libelle": "Faible demande : les louages peinent à se remplir.",
        "facteur_base": 0.35,
        "facteur_pointe": 0.6,
        "facteur_creux": 0.2,
        "part_en_ligne": 0.25,
    },
    "plat": {
        "libelle": "Demande constante : utile pour comparer deux exécutions.",
        "facteur_base": 1.0,
        "facteur_pointe": 1.0,
        "facteur_creux": 1.0,
        "part_en_ligne": 0.35,
    },
}


def creneau_du_profil(profil: dict[str, Any], heure: int) -> tuple[float, str]:
    """Multiplicateur d'arrivées et nom du créneau pour une heure simulée."""
    if heure in HEURES_POINTE:
        return float(profil["facteur_pointe"]), "POINTE"
    if heure in HEURES_CREUSES:
        return float(profil["facteur_creux"]), "CREUSE"
    return float(profil["facteur_base"]), "NORMALE"


def _nom_au_hasard(alea: random.Random) -> str:
    return f"{alea.choice(PRENOMS)} {alea.choice(NOMS)}"


@dataclass
class Journal:
    """Compte ce qui s'est réellement produit, pas ce qui était prévu."""

    pas: list[dict[str, Any]] = field(default_factory=list)
    passagers_guichet: int = 0
    passagers_refuses: int = 0
    reservations_en_ligne: int = 0
    reservations_refusees: int = 0
    motifs_de_refus: dict[str, int] = field(default_factory=dict)
    departs: int = 0
    departs_anticipes: int = 0
    arrivees: int = 0
    louages_crees: int = 0
    check_in: int = 0
    absences: int = 0
    annulations: int = 0
    reservations_concurrentes: int = 0
    collisions_concurrentes: int = 0
    reservations_composees: int = 0
    composees_echouees: int = 0
    compensations_reussies: int = 0
    compensations_incompletes: int = 0
    places_expirees: int = 0
    pannes: list[dict[str, Any]] = field(default_factory=list)
    incidents: list[str] = field(default_factory=list)


class Simulateur:
    """Pilote l'activité des deux stations et de la plateforme."""

    def __init__(self, banc: BancEssai, graine: int = 20261205) -> None:
        self.banc = banc
        self.alea = random.Random(graine)
        self.journal = Journal()
        # Voyages réservés en ligne et encore en vie : ils attendent soit un
        # check-in, soit une absence, soit une annulation. Le simulateur ne
        # retient que ce que la plateforme lui a répondu.
        self.voyages_en_cours: list[dict[str, Any]] = []
        self.stations = (
            {"id": "gafsa", "client": banc.gafsa_agent, "lecture": banc.gafsa,
             "tableau_bord": "/tableau-bord", "regles": {}},
            {"id": "sfax", "client": banc.sfax_agent, "lecture": banc.sfax,
             "tableau_bord": "/statistiques/tableau-bord", "regles": {}},
        )

    def charger_regles(self) -> dict[str, dict[str, Any]]:
        """Lit les règles métier publiées par chaque station.

        Le simulateur ne suppose pas les seuils : il les demande au service,
        comme le ferait un agent qui consulte son tableau de bord. Un départ
        anticipé n'est donc tenté que lorsque la station l'autorise.
        """
        regles: dict[str, dict[str, Any]] = {}
        for station in self.stations:
            bord = station["lecture"].get(station["tableau_bord"])
            station["regles"] = bord.get("regles_metier", {})
            regles[station["id"]] = station["regles"]
        return regles

    # ------------------------------------------------------------------ #
    # Horloge commune
    # ------------------------------------------------------------------ #
    def regler_horloge(self, instant: datetime, vitesse: float = 1.0) -> None:
        """Règle l'horloge de la plateforme, qui propage aux stations."""
        self.banc.plateforme.post(
            "/admin/horloge",
            {"reference_simulee": instant.isoformat(), "vitesse": vitesse,
             "propager": True},
            cle_api=self.banc.adresses.cle_admin_plateforme)

    # ------------------------------------------------------------------ #
    # Gestes d'exploitation
    # ------------------------------------------------------------------ #
    def louages(self, station: dict[str, Any],
                destination: Optional[str] = None,
                actifs_seulement: bool = True) -> list[dict[str, Any]]:
        parametres: dict[str, Any] = {"actifs_seulement": actifs_seulement}
        if destination:
            parametres["destination"] = destination
        return station["lecture"].get("/louages", parametres=parametres)

    def destinations(self, station: dict[str, Any]) -> list[str]:
        return [d["ville"] for d in station["lecture"].get("/destinations")
                if d.get("actif", True)]

    def presenter_passager(self, station: dict[str, Any], destination: str
                           ) -> Optional[str]:
        """Un voyageur se présente au guichet pour une destination."""
        candidats = [l for l in self.louages(station, destination)
                     if l["etat"] in ETATS_ACCUEILLANTS
                     and l["disponibilite"]["places_libres"] >= 1]
        if not candidats:
            self.journal.passagers_refuses += 1
            return None
        cible = min(candidats, key=lambda l: l["position_file"])
        try:
            station["client"].post(f"/louages/{cible['id']}/passagers",
                                   {"nom": _nom_au_hasard(self.alea),
                                    "nb_places": 1})
            self.journal.passagers_guichet += 1
            return cible["id"]
        except EchecService as erreur:
            # Course perdue : un autre passager a pris la place entre-temps.
            self.journal.passagers_refuses += 1
            self.journal.incidents.append(f"guichet {station['id']} : {erreur.message}")
            return None

    def faire_partir(self, station: dict[str, Any], maintenant: datetime,
                     patience_minutes: int) -> list[str]:
        """Fait partir les louages complets, et ceux qui ont trop attendu.

        Une station ne retient pas indéfiniment un véhicule à moitié plein :
        passé un certain temps d'attente, l'agent décide un départ anticipé.
        Ce geste existe dans le service (`force`), avec son motif ; il n'est
        pas inventé ici.
        """
        partis: list[str] = []
        for louage in self.louages(station):
            force = False
            if louage["etat"] != "PRET_A_PARTIR":
                if louage["etat"] not in ETATS_ACCUEILLANTS:
                    continue
                disponibilite = louage["disponibilite"]
                a_bord = disponibilite["places_occupees"]
                depuis = louage.get("remplissage_debut_le") or louage["cree_le"]
                debut = datetime.fromisoformat(depuis.replace("Z", "+00:00"))
                attente = (maintenant - debut).total_seconds() / 60
                if attente < patience_minutes:
                    continue
                # Le minimum de passagers vient de la règle publiée par la
                # station, pas d'une valeur choisie par le simulateur.
                taux = station["regles"].get("occupation_min_depart_force")
                if taux is None:
                    continue
                minimum = max(1, math.ceil(disponibilite["places_capacite"]
                                           * float(taux)))
                if a_bord < minimum:
                    continue
                force = True
            corps = {"force": force,
                     "motif": ("Attente prolongée : départ anticipé décidé "
                               "par la station") if force else None}
            try:
                station["client"].post(f"/louages/{louage['id']}/depart", corps)
                partis.append(louage["id"])
                self.journal.departs += 1
                if force:
                    self.journal.departs_anticipes += 1
            except EchecService as erreur:
                self.journal.incidents.append(
                    f"départ {louage['id']} refusé : {erreur.message}")
        return partis

    def faire_arriver(self, station: dict[str, Any], maintenant: datetime
                      ) -> list[str]:
        """Confirme l'arrivée des louages dont la durée de route est écoulée."""
        arrives: list[str] = []
        for louage in self.louages(station, actifs_seulement=False):
            if louage["etat"] != "EN_TRAJET" or not louage.get("depart_le"):
                continue
            depart = datetime.fromisoformat(louage["depart_le"].replace("Z", "+00:00"))
            if maintenant < depart + timedelta(minutes=louage["duree_minutes"]):
                continue
            try:
                station["client"].post(f"/louages/{louage['id']}/arrivee",
                                       {"motif": None})
                arrives.append(louage["id"])
                self.journal.arrivees += 1
            except EchecService as erreur:
                self.journal.incidents.append(
                    f"arrivée {louage['id']} refusée : {erreur.message}")
        return arrives

    def remettre_en_file(self, station: dict[str, Any]) -> int:
        """Replace les véhicules arrivés dans la file d'attente.

        Un véhicule qui a terminé sa course redevient disponible : c'est ce
        qui entretient l'activité, exactement comme dans une vraie station.
        """
        vehicules = station["lecture"].get("/vehicules")
        destinations = station["lecture"].get("/destinations")
        occupes = {l["vehicule_id"] for l in self.louages(station, actifs_seulement=False)
                   if l["etat"] not in ("ARRIVE", "INDISPONIBLE")}
        libres = [v for v in vehicules if v.get("actif", True)
                  and v["id"] not in occupes]
        actives = [d for d in destinations if d.get("actif", True)]
        crees = 0
        for vehicule in libres:
            destination = self.alea.choice(actives)
            try:
                station["client"].post(
                    "/louages", None,
                    parametres={"vehicule_id": vehicule["id"],
                                "destination_id": destination["id"]})
                crees += 1
                self.journal.louages_crees += 1
            except EchecService as erreur:
                self.journal.incidents.append(
                    f"mise en file {station['id']}/{vehicule['id']} : "
                    f"{erreur.message}")
        return crees

    # ------------------------------------------------------------------ #
    # Demande passant par la plateforme
    # ------------------------------------------------------------------ #
    def reserver_en_ligne(self, depart: str, arrivee: str) -> dict[str, Any]:
        """Un voyageur passe par LouageConnect plutôt que par le guichet."""
        identifiant = f"sim-{uuid.uuid4().hex[:10]}"
        nom = _nom_au_hasard(self.alea)
        correlation = f"simulation-{uuid.uuid4().hex[:8]}"
        try:
            compte = self.banc.plateforme.post("/inscription", {
                "identifiant": identifiant, "nom_complet": nom,
                "mot_de_passe": "simulation-louageconnect"})
            recherche = self.banc.plateforme.post(
                "/recherche", {"ville_depart": depart, "ville_arrivee": arrivee,
                               "nb_places": 1},
                correlation=correlation)
            reservables = [i for i in recherche["itineraires"]
                           if i["reservable_integralement"]]
            if not reservables:
                motif = recherche["diagnostic"]["message"]
                self.journal.reservations_refusees += 1
                self._noter_refus("[POST /recherche] aucun itinéraire "
                                  "entièrement réservable — " + motif)
                return {"reussi": False, "trajet": f"{depart} → {arrivee}",
                        "motif": motif, "correlation_id": correlation}
            workflow = self.banc.plateforme.post(
                "/reservations",
                {"itineraire": reservables[0], "nom_passager": nom,
                 "nb_places": 1, "confirmer": True},
                jeton=compte["access_token"], correlation=correlation,
                cle_idempotence=f"simulation-{identifiant}")
            self.journal.reservations_en_ligne += 1
            nb_segments = len(reservables[0]["segments"])
            if nb_segments > 1:
                self.journal.reservations_composees += 1
            codes = [r["code"] for r in
                     workflow.get("resultat", {}).get("reservations", [])]
            voyage = {
                "reussi": True, "trajet": f"{depart} → {arrivee}",
                "workflow_id": workflow["id"], "etat": workflow["etat"],
                "correlation_id": correlation,
                "segments": nb_segments,
                "stations": reservables[0]["stations"],
                "codes": codes,
                "jeton": compte["access_token"],
            }
            self.voyages_en_cours.append(voyage)
            # Le jeton ne sort pas du simulateur : il sert au check-in et à
            # l'annulation du même voyageur, et n'est pas journalisé.
            return {cle: valeur for cle, valeur in voyage.items()
                    if cle != "jeton"}
        except EchecService as erreur:
            self.journal.reservations_refusees += 1
            self._noter_refus(f"[{erreur.operation}] {erreur.message}")
            echec = {"reussi": False, "trajet": f"{depart} → {arrivee}",
                     "operation": erreur.operation, "motif": erreur.message,
                     "correlation_id": correlation}
            # Un échec de réservation composée doit laisser les stations
            # propres : on relit l'état du workflow pour le vérifier, sans
            # rien supposer.
            details = getattr(erreur, "details", None) or {}
            workflow_id = None
            if isinstance(details, dict):
                workflow_id = (details.get("workflow_id")
                               or (details.get("workflow") or {}).get("id"))
            if workflow_id:
                echec.update(self._verifier_compensation(workflow_id))
            return echec

    def _verifier_compensation(self, workflow_id: str) -> dict[str, Any]:
        """Relit chez la plateforme ce qu'est devenu un workflow en échec."""
        try:
            detail = self.banc.plateforme.get(
                f"/supervision/workflows/{workflow_id}")
        except EchecService as erreur:
            self.journal.incidents.append(
                f"workflow {workflow_id} illisible : {erreur.message}")
            return {"workflow_id": workflow_id}
        etat_compensation = detail.get("compensation_etat")
        if (detail.get("itineraire") or {}).get("nb_correspondances", 0) >= 1                 or len(detail.get("etapes") or []) > 1:
            self.journal.composees_echouees += 1
        if etat_compensation == "REUSSIE":
            self.journal.compensations_reussies += 1
        elif etat_compensation not in (None, "NON_REQUISE"):
            self.journal.compensations_incompletes += 1
        return {"workflow_id": workflow_id, "etat": detail.get("etat"),
                "compensation": etat_compensation}

    def _noter_refus(self, motif: str) -> None:
        cle = motif.strip()[:120]
        self.journal.motifs_de_refus[cle] = (
            self.journal.motifs_de_refus.get(cle, 0) + 1)

    # ------------------------------------------------------------------ #
    # Après la réservation : présentation, absence, annulation
    # ------------------------------------------------------------------ #
    def suites_des_voyages(self, part_presentation: float,
                           part_annulation: float) -> dict[str, int]:
        """Décide du sort des voyages réservés au pas précédent.

        Un voyageur qui a réservé en ligne fait l'une de trois choses : il se
        présente (check-in), il annule, ou il ne vient pas. Les trois sont
        des gestes réels : les deux premiers passent par un service de la
        plateforme, le troisième ne passe par rien — c'est précisément ce qui
        le définit, et c'est la station qui finit par reprendre la place.
        """
        bilan = {"check_in": 0, "annulations": 0, "absences": 0}
        restants: list[dict[str, Any]] = []
        for voyage in self.voyages_en_cours:
            tirage = self.alea.random()
            if tirage < part_annulation:
                if self._annuler(voyage):
                    bilan["annulations"] += 1
                    continue
                restants.append(voyage)
            elif tirage < part_annulation + part_presentation:
                faits = self._check_in(voyage)
                bilan["check_in"] += faits
                if faits == 0:
                    restants.append(voyage)
            else:
                # Absence : rien n'est appelé. La place reste détenue par la
                # station jusqu'à son propre balayage des expirations.
                bilan["absences"] += 1
                self.journal.absences += 1
        self.voyages_en_cours = restants
        return bilan

    def _check_in(self, voyage: dict[str, Any]) -> int:
        faits = 0
        for code in voyage.get("codes", []):
            try:
                self.banc.plateforme.post(
                    f"/reservations/{code}/check-in", None,
                    jeton=voyage["jeton"],
                    correlation=f"checkin-{uuid.uuid4().hex[:8]}")
                faits += 1
                self.journal.check_in += 1
            except EchecService as erreur:
                self.journal.incidents.append(
                    f"check-in {code} refusé : {erreur.message}")
        return faits

    def _annuler(self, voyage: dict[str, Any]) -> bool:
        try:
            self.banc.plateforme.delete(
                f"/voyages/{voyage['workflow_id']}",
                parametres={"motif": "Annulation du voyageur (simulation)"},
                jeton=voyage["jeton"],
                correlation=f"annulation-{uuid.uuid4().hex[:8]}")
            self.journal.annulations += 1
            return True
        except EchecService as erreur:
            self.journal.incidents.append(
                f"annulation {voyage['workflow_id']} refusée : {erreur.message}")
            return False

    def balayer_expirations(self) -> int:
        """Demande aux stations de reprendre les places non honorées.

        C'est l'opération d'administration de chaque station, relayée par la
        plateforme : celle-ci n'écrit pas dans leurs bases, elle le leur
        demande.
        """
        try:
            resultat = self.banc.plateforme.post(
                "/admin/stations/balayer-expirations", None,
                cle_api=self.banc.adresses.cle_admin_plateforme)
        except EchecService as erreur:
            self.journal.incidents.append(
                f"balayage des expirations : {erreur.message}")
            return 0
        total = 0
        for valeur in (resultat or {}).get("stations", {}).values():
            if isinstance(valeur, dict):
                total += int(valeur.get("expirees")
                             or valeur.get("places_expirees") or 0)
        self.journal.places_expirees += total
        return total

    # ------------------------------------------------------------------ #
    # Réservations concurrentes
    # ------------------------------------------------------------------ #
    def reserver_en_concurrence(self, depart: str, arrivee: str,
                                nb: int) -> list[dict[str, Any]]:
        """Lance plusieurs réservations à la fois sur la même liaison.

        Les places sont rares : plusieurs voyageurs qui visent le même louage
        au même instant doivent obtenir des réponses cohérentes — l'un la
        place, l'autre un refus motivé. Rien n'est sérialisé côté simulateur :
        les appels partent vraiment en parallèle.
        """
        with ThreadPoolExecutor(max_workers=nb) as groupe:
            resultats = list(groupe.map(
                lambda _: self.reserver_en_ligne(depart, arrivee), range(nb)))
        self.journal.reservations_concurrentes += nb
        refus = sum(1 for r in resultats if not r["reussi"])
        self.journal.collisions_concurrentes += refus
        return resultats

    # ------------------------------------------------------------------ #
    # Défaillance temporaire d'un service
    # ------------------------------------------------------------------ #
    def basculer_station(self, cle: str, arreter: bool) -> bool:
        """Arrête ou relance réellement une station, par les scripts du projet.

        Il n'existe pas de « mode panne » dans les applications, et il ne
        doit pas en exister : une panne, c'est un service qui ne répond
        plus. Le simulateur utilise donc les mêmes scripts que l'exploitant.
        """
        script = "arreter-tout.ps1" if arreter else "demarrer-tout.ps1"
        commande = ["powershell", "-ExecutionPolicy", "Bypass", "-File",
                    str(PROJET / "scripts" / script), "-Seulement", cle]
        try:
            acheve = subprocess.run(commande, capture_output=True, text=True,
                                    timeout=300)
        except (OSError, subprocess.SubprocessError) as erreur:
            self.journal.incidents.append(
                f"bascule de la station {cle} impossible : {erreur}")
            return False
        reussi = acheve.returncode == 0
        self.journal.pannes.append({
            "station": cle,
            "action": "arret" if arreter else "redemarrage",
            "reussi": reussi,
            "horodatage": datetime.now(timezone.utc).isoformat(),
        })
        if not reussi:
            self.journal.incidents.append(
                f"script {script} pour {cle} : code {acheve.returncode}")
        return reussi

    # ------------------------------------------------------------------ #
    # Boucle principale
    # ------------------------------------------------------------------ #
    def jouer(self, debut: datetime, duree_minutes: int, pas_minutes: int,
              arrivees_par_pas: int, part_en_ligne: float,
              liaisons_en_ligne: list[tuple[str, str]],
              patience_minutes: int = 45,
              profil: Optional[dict[str, Any]] = None,
              vitesse: float = 1.0,
              voyageurs_max: Optional[int] = None,
              part_presentation: float = 0.7,
              part_annulation: float = 0.1,
              concurrence: int = 0,
              panne_station: Optional[str] = None,
              panne_debut: int = 0, panne_duree: int = 0,
              mode: str = "automatique") -> Journal:
        """Joue la simulation, pas par pas.

        En mode manuel, chaque pas attend une instruction de l'opérateur :
        « Entrée » pour le pas suivant, « t » pour aller jusqu'au bout,
        « q » pour arrêter. Rien d'autre ne change entre les deux modes :
        ce sont les mêmes gestes, aux mêmes services.
        """
        profil = profil or PROFILS["plat"]
        instant = debut
        fin = debut + timedelta(minutes=duree_minutes)
        numero = 0
        restants = voyageurs_max
        automatique = (mode == "automatique")
        panne_en_cours = False

        while instant < fin:
            numero += 1
            self.regler_horloge(instant, vitesse)
            facteur, creneau = creneau_du_profil(profil, instant.hour)
            arrivees_du_pas = max(0, int(round(arrivees_par_pas * facteur)))
            if restants is not None:
                arrivees_du_pas = min(arrivees_du_pas,
                                      max(0, restants // max(1, len(self.stations))))

            resume: dict[str, Any] = {
                "pas": numero,
                "instant_simule": instant.isoformat(),
                "creneau": creneau,
                "facteur_frequentation": round(facteur, 2),
                "guichet": 0, "refuses": 0, "departs": [], "arrivees": [],
                "louages_remis_en_file": 0, "reservations": [],
                "check_in": 0, "annulations": 0, "absences": 0,
                "places_expirees": 0, "panne": None,
            }

            # Défaillance temporaire : la station est réellement arrêtée,
            # puis réellement relancée.
            if panne_station and panne_duree > 0:
                if not panne_en_cours and numero == panne_debut:
                    if self.basculer_station(panne_station, arreter=True):
                        panne_en_cours = True
                        resume["panne"] = f"{panne_station} arrêtée"
                elif panne_en_cours and numero == panne_debut + panne_duree:
                    if self.basculer_station(panne_station, arreter=False):
                        panne_en_cours = False
                        resume["panne"] = f"{panne_station} relancée"

            # Les voyageurs se présentent aux guichets.
            for station in self.stations:
                try:
                    villes = self.destinations(station)
                except EchecService as erreur:
                    self.journal.incidents.append(
                        f"destinations {station['id']} : {erreur.message}")
                    continue
                if not villes:
                    continue
                for _ in range(arrivees_du_pas):
                    if self.alea.random() < part_en_ligne:
                        continue  # ce voyageur passera par la plateforme
                    avant = self.journal.passagers_guichet
                    self.presenter_passager(station, self.alea.choice(villes))
                    resume["guichet"] += self.journal.passagers_guichet - avant
                    if restants is not None:
                        restants -= 1

            # Une part de la demande passe par la plateforme.
            nb_en_ligne = max(0, round(arrivees_du_pas * 2 * part_en_ligne))
            if restants is not None:
                nb_en_ligne = min(nb_en_ligne, max(0, restants))
            for _ in range(nb_en_ligne):
                depart, arrivee = self.alea.choice(liaisons_en_ligne)
                resume["reservations"].append(
                    self.reserver_en_ligne(depart, arrivee))
                if restants is not None:
                    restants -= 1

            # Réservations concurrentes : plusieurs voyageurs visent la même
            # liaison au même instant.
            if concurrence > 1:
                depart, arrivee = self.alea.choice(liaisons_en_ligne)
                resume["reservations"].extend(
                    self.reserver_en_concurrence(depart, arrivee, concurrence))

            # Le sort des voyages réservés aux pas précédents.
            suites = self.suites_des_voyages(part_presentation, part_annulation)
            resume.update(suites)

            # Les places non honorées sont reprises par les stations.
            resume["places_expirees"] = self.balayer_expirations()

            # Les louages pleins partent, ceux qui ont roulé arrivent.
            for station in self.stations:
                resume["departs"].extend(
                    self.faire_partir(station, instant, patience_minutes))
                resume["arrivees"].extend(self.faire_arriver(station, instant))
                resume["louages_remis_en_file"] += self.remettre_en_file(station)

            resume["refuses"] = self.journal.passagers_refuses
            self.journal.pas.append(resume)
            print(f"  pas {numero:>3} — {instant.strftime('%H:%M')} "
                  f"[{creneau:<7}] : {resume['guichet']} au guichet, "
                  f"{len(resume['reservations'])} en ligne, "
                  f"{resume['check_in']} check-in, "
                  f"{resume['annulations']} annul., "
                  f"{resume['absences']} absence(s), "
                  f"{len(resume['departs'])} départ(s), "
                  f"{len(resume['arrivees'])} arrivée(s)"
                  + (f" — {resume['panne']}" if resume["panne"] else ""),
                  flush=True)

            if not automatique:
                reponse = input("    [Entrée] pas suivant · t : terminer en "
                                "automatique · q : arrêter > ").strip().lower()
                if reponse == "q":
                    print("    Simulation interrompue par l'opérateur.")
                    break
                if reponse == "t":
                    automatique = True

            instant += timedelta(minutes=pas_minutes)
            if restants is not None and restants <= 0:
                print("    Nombre de voyageurs demandé atteint.")
                break

        # Une panne laissée ouverte serait un service arrêté à l'insu de
        # l'exploitant : on relance avant de rendre la main.
        if panne_en_cours and panne_station:
            self.basculer_station(panne_station, arreter=False)

        # L'horloge revient au temps réel : la simulation ne laisse pas les
        # services dans un état de test.
        self.banc.plateforme.post(
            "/admin/horloge",
            {"reference_simulee": None, "vitesse": 1.0, "propager": True},
            cle_api=self.banc.adresses.cle_admin_plateforme)
        return self.journal


# --------------------------------------------------------------------------- #
# Programme principal
# --------------------------------------------------------------------------- #
def executer(duree_minutes: int, pas_minutes: int, arrivees: int,
             part_en_ligne: Optional[float], patience_minutes: int,
             graine: int, reinitialiser: bool, dossier: Path,
             profil_nom: str = "journee-normale", vitesse: float = 1.0,
             voyageurs_max: Optional[int] = None,
             part_presentation: float = 0.7, part_annulation: float = 0.1,
             concurrence: int = 0, panne_station: Optional[str] = None,
             panne_debut: int = 0, panne_duree: int = 0,
             mode: str = "automatique") -> dict[str, Any]:
    banc = BancEssai()
    try:
        etat = banc.etat_services()
        manquants = [nom for nom, e in etat.items() if not e["joignable"]]
        if manquants:
            raise SystemExit("Services indisponibles : " + ", ".join(manquants))
        banc.authentifier_agents()
        if reinitialiser:
            banc.reinitialiser()
            print("État initial restauré par les opérations d'administration "
                  "de chaque service.")

        profil = PROFILS[profil_nom]
        if part_en_ligne is None:
            part_en_ligne = float(profil["part_en_ligne"])

        simulateur = Simulateur(banc, graine=graine)
        regles = simulateur.charger_regles()
        for identifiant, contenu in regles.items():
            print(f"Règles publiées par {identifiant} : {contenu}")
        # Les liaisons demandées en ligne incluent volontairement une liaison
        # qu'aucune station ne dessert seule : elle n'existe que par
        # composition.
        liaisons = [("Gafsa", "Gabès"), ("Gafsa", "Sfax"), ("Sfax", "Gabès"),
                    ("Gafsa", "Mahdia"), ("Sfax", "Tunis")]
        # Le temps simulé part de l'instant réel et avance : une horloge
        # reculée rendrait négatif l'âge des louages déjà en file.
        debut = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        print()
        print(f"Simulation de {duree_minutes} minutes de temps simulé, "
              f"par pas de {pas_minutes} minutes, vitesse ×{vitesse}.")
        print(f"Profil « {profil_nom} » : {profil['libelle']}")
        print(f"Mode : {mode}.")
        journal = simulateur.jouer(
            debut, duree_minutes, pas_minutes, arrivees, part_en_ligne,
            liaisons, patience_minutes, profil=profil, vitesse=vitesse,
            voyageurs_max=voyageurs_max, part_presentation=part_presentation,
            part_annulation=part_annulation, concurrence=concurrence,
            panne_station=panne_station, panne_debut=panne_debut,
            panne_duree=panne_duree, mode=mode)

        rapport = _rapport(banc, journal, {
            "regles_metier_lues_aupres_des_stations": regles,
            "profil_de_frequentation": profil_nom,
            "profil_description": profil["libelle"],
            "heures_de_pointe": list(HEURES_POINTE),
            "heures_creuses": list(HEURES_CREUSES),
            "mode": mode,
            "duree_simulee_minutes": duree_minutes,
            "pas_minutes": pas_minutes,
            "vitesse_du_temps_simule": vitesse,
            "arrivees_par_pas_et_station": arrivees,
            "nombre_de_voyageurs_demande": voyageurs_max,
            "part_demande_en_ligne": part_en_ligne,
            "part_presentation_check_in": part_presentation,
            "part_annulation": part_annulation,
            "reservations_concurrentes_par_pas": concurrence,
            "panne": ({"station": panne_station, "pas_debut": panne_debut,
                       "duree_en_pas": panne_duree}
                      if panne_station and panne_duree else None),
            "patience_avant_depart_anticipe_minutes": patience_minutes,
            "graine_aleatoire": graine,
            "debut_simule": debut.isoformat(),
        })
        _ecrire(rapport, journal, dossier)
        _afficher(rapport)
        return rapport
    finally:
        banc.fermer()


def _rapport(banc: BancEssai, journal: Journal,
             parametres: dict[str, Any]) -> dict[str, Any]:
    """Compose le rapport à partir de ce que les services déclarent après coup."""
    observations: dict[str, Any] = {}
    for nom, client, chemin in (
        ("gafsa", banc.gafsa_agent, "/statistiques/frequentation"),
        ("sfax", banc.sfax_agent, "/statistiques/frequentation"),
    ):
        try:
            observations[nom] = client.get(chemin)
        except EchecService as erreur:
            observations[nom] = {"erreur": str(erreur)}
    try:
        supervision = banc.plateforme.get("/supervision/appels/statistiques")
    except EchecService as erreur:
        supervision = {"erreur": str(erreur)}
    try:
        saga = banc.plateforme.get("/supervision/saga")
    except EchecService as erreur:
        saga = {"erreur": str(erreur)}
    try:
        demande = banc.plateforme.get("/supervision/demande")
    except EchecService as erreur:
        demande = {"erreur": str(erreur)}

    return {
        "simulation": "activité des stations et demande en ligne",
        "execute_le": datetime.now(timezone.utc).isoformat(),
        "parametres": parametres,
        "activite_produite": {
            "passagers_au_guichet": journal.passagers_guichet,
            "passagers_refuses_au_guichet": journal.passagers_refuses,
            "reservations_en_ligne_reussies": journal.reservations_en_ligne,
            "reservations_en_ligne_refusees": journal.reservations_refusees,
            "motifs_de_refus_en_ligne": dict(sorted(
                journal.motifs_de_refus.items(), key=lambda e: -e[1])),
            "departs_confirmes": journal.departs,
            "dont_departs_anticipes": journal.departs_anticipes,
            "arrivees_confirmees": journal.arrivees,
            "louages_remis_en_file": journal.louages_crees,
            "check_in_effectues": journal.check_in,
            "absences_de_voyageurs": journal.absences,
            "annulations_de_voyageurs": journal.annulations,
            "places_reprises_par_les_stations": journal.places_expirees,
            "reservations_lancees_en_concurrence": journal.reservations_concurrentes,
            "refus_lors_des_acces_concurrents": journal.collisions_concurrentes,
            "reservations_composees_reussies": journal.reservations_composees,
            "reservations_composees_echouees": journal.composees_echouees,
            "compensations_reussies": journal.compensations_reussies,
            "compensations_incompletes": journal.compensations_incompletes,
            "pannes_provoquees": journal.pannes,
            "incidents": journal.incidents[:40],
            "nb_incidents": len(journal.incidents),
        },
        "observations_des_stations": observations,
        "appels_de_services_web": supervision,
        "orchestration": saga,
        "demande_observee": demande,
        "appels_du_simulateur": {
            "voyageur": banc.compteur_voyageur.resume(),
            "agent": banc.compteur_agent.resume(),
        },
        "methode": (
            "Chaque passager, départ, arrivée et réservation de cette "
            "simulation est un appel réel au service Web concerné. Les "
            "statistiques ci-dessus sont celles que les stations et la "
            "plateforme calculent elles-mêmes à partir de cette activité."),
    }


def _ecrire(rapport: dict[str, Any], journal: Journal, dossier: Path) -> None:
    dossier.mkdir(parents=True, exist_ok=True)
    marque = datetime.now().strftime("%Y%m%d-%H%M%S")

    chemin_json = dossier / f"simulation-{marque}.json"
    chemin_json.write_text(json.dumps(rapport, ensure_ascii=False, indent=2),
                           encoding="utf-8")

    chemin_csv = dossier / f"simulation-{marque}-pas.csv"
    with chemin_csv.open("w", encoding="utf-8-sig", newline="") as fichier:
        redacteur = csv.DictWriter(
            fichier, delimiter=";",
            fieldnames=["pas", "instant_simule", "creneau",
                        "facteur_frequentation", "passagers_guichet",
                        "reservations_en_ligne", "reservations_reussies",
                        "check_in", "annulations", "absences",
                        "places_expirees", "departs", "arrivees",
                        "louages_remis_en_file", "panne"])
        redacteur.writeheader()
        for pas in journal.pas:
            redacteur.writerow({
                "pas": pas["pas"],
                "instant_simule": pas["instant_simule"],
                "creneau": pas.get("creneau", ""),
                "facteur_frequentation": pas.get("facteur_frequentation", ""),
                "passagers_guichet": pas["guichet"],
                "reservations_en_ligne": len(pas["reservations"]),
                "reservations_reussies": sum(1 for r in pas["reservations"]
                                             if r["reussi"]),
                "check_in": pas.get("check_in", 0),
                "annulations": pas.get("annulations", 0),
                "absences": pas.get("absences", 0),
                "places_expirees": pas.get("places_expirees", 0),
                "departs": len(pas["departs"]),
                "arrivees": len(pas["arrivees"]),
                "louages_remis_en_file": pas["louages_remis_en_file"],
                "panne": pas.get("panne") or "",
            })
    print(f"\nRésultats enregistrés :\n  {chemin_json}\n  {chemin_csv}")


def _afficher(rapport: dict[str, Any]) -> None:
    activite = rapport["activite_produite"]
    print("\n" + "=" * 78)
    print("ACTIVITÉ PRODUITE PAR LES SERVICES WEB")
    print("=" * 78)
    for libelle, cle in (
        ("Passagers enregistrés au guichet", "passagers_au_guichet"),
        ("Passagers refusés (aucune place)", "passagers_refuses_au_guichet"),
        ("Réservations en ligne réussies", "reservations_en_ligne_reussies"),
        ("Réservations en ligne refusées", "reservations_en_ligne_refusees"),
        ("Départs confirmés", "departs_confirmes"),
        ("  dont départs anticipés (attente)", "dont_departs_anticipes"),
        ("Arrivées confirmées", "arrivees_confirmees"),
        ("Véhicules remis en file", "louages_remis_en_file"),
        ("Check-in effectués", "check_in_effectues"),
        ("Voyageurs absents (aucun check-in)", "absences_de_voyageurs"),
        ("Annulations par le voyageur", "annulations_de_voyageurs"),
        ("Places reprises par les stations", "places_reprises_par_les_stations"),
        ("Réservations lancées en concurrence", "reservations_lancees_en_concurrence"),
        ("  dont refusées (place déjà prise)", "refus_lors_des_acces_concurrents"),
        ("Réservations composées réussies", "reservations_composees_reussies"),
        ("Réservations composées échouées", "reservations_composees_echouees"),
        ("  compensations réussies", "compensations_reussies"),
        ("  compensations incomplètes", "compensations_incompletes"),
    ):
        print(f"{libelle:<42}{activite[cle]:>8}")

    if activite.get("pannes_provoquees"):
        print("")
        print("Défaillances provoquées pendant la simulation :")
        for panne in activite["pannes_provoquees"]:
            etat = "effectuée" if panne["reussi"] else "ÉCHOUÉE"
            print(f"  {panne['horodatage']} — {panne['action']} de "
                  f"{panne['station']} : {etat}")

    print("\nCe que les stations observent maintenant :")
    for station, stats in rapport["observations_des_stations"].items():
        if "erreur" in stats:
            print(f"  {station} : {stats['erreur']}")
            continue
        total = stats.get("total", {})
        print(f"  {station} : {total.get('departs')} départ(s) observé(s), "
              f"{total.get('voyageurs')} voyageur(s), remplissage moyen "
              f"{total.get('duree_remplissage_moyenne_minutes')} min, "
              f"taux d'occupation moyen {total.get('taux_occupation_moyen')}")

    appels = rapport["appels_de_services_web"]
    if appels.get("appels"):
        print(f"\nAppels de services Web émis par la plateforme : "
              f"{appels['appels']} ({appels['succes']} succès, "
              f"{appels['echecs']} échec(s)), moyenne "
              f"{appels['duree_moyenne_ms']} ms.")


def principal(argv: Optional[list[str]] = None) -> int:
    analyseur = argparse.ArgumentParser(
        description="Simulateur d'activité de LouageConnect.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=("Profils disponibles :\n" + "\n".join(
            f"  {nom:<16}{contenu['libelle']}"
            for nom, contenu in PROFILS.items())))
    analyseur.add_argument("--profil", choices=sorted(PROFILS),
                           default="journee-normale",
                           help="profil de fréquentation (défaut : "
                                "journee-normale)")
    analyseur.add_argument("--mode", choices=("automatique", "manuel"),
                           default="automatique",
                           help="manuel : l'opérateur avance pas à pas")
    analyseur.add_argument("--duree", type=int, default=240,
                           help="durée simulée en minutes (défaut : 240)")
    analyseur.add_argument("--pas", type=int, default=20,
                           help="pas de simulation en minutes (défaut : 20)")
    analyseur.add_argument("--vitesse", type=float, default=1.0,
                           help="vitesse du temps simulé, propagée aux "
                                "stations (défaut : 1.0)")
    analyseur.add_argument("--arrivees", type=int, default=4,
                           help="voyageurs par pas et par station avant "
                                "application du profil (défaut : 4)")
    analyseur.add_argument("--voyageurs", type=int, default=None,
                           help="nombre total de voyageurs à produire ; la "
                                "simulation s'arrête quand il est atteint")
    analyseur.add_argument("--part-en-ligne", type=float, default=None,
                           help="part de la demande passant par la "
                                "plateforme (défaut : celle du profil)")
    analyseur.add_argument("--part-presentation", type=float, default=0.7,
                           help="part des voyages suivis d'un check-in "
                                "(défaut : 0.7)")
    analyseur.add_argument("--part-annulation", type=float, default=0.1,
                           help="part des voyages annulés par le voyageur "
                                "(défaut : 0.1) ; le reste est une absence")
    analyseur.add_argument("--concurrence", type=int, default=0,
                           help="réservations simultanées sur une même "
                                "liaison à chaque pas (0 : aucune)")
    analyseur.add_argument("--panne-station", choices=("gafsa", "sfax"),
                           default=None,
                           help="station réellement arrêtée pendant la "
                                "simulation, puis relancée")
    analyseur.add_argument("--panne-debut", type=int, default=3,
                           help="numéro du pas où la panne commence")
    analyseur.add_argument("--panne-duree", type=int, default=2,
                           help="durée de la panne, en pas de simulation")
    analyseur.add_argument("--patience", type=int, default=45,
                           help="attente maximale avant départ anticipé (min)")
    analyseur.add_argument("--graine", type=int, default=20261205,
                           help="graine aléatoire, pour rejouer à l'identique")
    analyseur.add_argument("--sans-reinitialisation", action="store_true",
                           help="enchaîne sur l'état courant des services")
    analyseur.add_argument("--resultats", type=Path, default=DOSSIER_RESULTATS,
                           help="dossier de sortie")
    arguments = analyseur.parse_args(argv)

    if arguments.part_presentation + arguments.part_annulation > 1:
        analyseur.error("--part-presentation et --part-annulation ne peuvent "
                        "pas dépasser 1 à elles deux : le reste représente "
                        "les voyageurs absents.")

    executer(arguments.duree, arguments.pas, arguments.arrivees,
             arguments.part_en_ligne, arguments.patience, arguments.graine,
             not arguments.sans_reinitialisation, arguments.resultats,
             profil_nom=arguments.profil, vitesse=arguments.vitesse,
             voyageurs_max=arguments.voyageurs,
             part_presentation=arguments.part_presentation,
             part_annulation=arguments.part_annulation,
             concurrence=arguments.concurrence,
             panne_station=arguments.panne_station,
             panne_debut=arguments.panne_debut,
             panne_duree=arguments.panne_duree,
             mode=arguments.mode)
    return 0


if __name__ == "__main__":
    sys.exit(principal())
