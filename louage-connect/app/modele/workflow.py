# -*- coding: utf-8 -*-
"""Modèle des workflows d'orchestration (Saga).

Une réservation de voyage touche plusieurs stations autonomes. Aucune
transaction distribuée n'est possible : les stations ne partagent ni base, ni
coordinateur, et c'est voulu — c'est la définition même de l'autonomie des
services. La plateforme applique donc le patron **Saga** :

* le voyage est découpé en **étapes avançantes** (bloquer une place, confirmer
  une place), exécutées dans l'ordre ;
* chaque étape avançante possède une **transaction compensatoire** (annuler la
  place) qui défait son effet ;
* si une étape échoue, les étapes déjà réussies sont compensées en ordre
  inverse ;
* l'état du workflow est **persisté à chaque transition**, afin qu'un
  redémarrage de la plateforme ne laisse jamais une place bloquée chez un
  partenaire sans que personne ne s'en occupe.

La cohérence obtenue est *éventuelle* et *compensatoire*, non atomique : c'est
la propriété réellement atteignable entre services autonomes, et elle est
affichée comme telle dans les interfaces.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Optional

# --------------------------------------------------------------------------- #
# États d'un workflow
# --------------------------------------------------------------------------- #
CREE = "CREE"                          # enregistré, aucune étape exécutée
EN_COURS = "EN_COURS"                  # étapes avançantes en cours
PLACES_BLOQUEES = "PLACES_BLOQUEES"    # tous les segments bloqués (temporaire)
CONFIRME = "CONFIRME"                  # tous les segments confirmés
ECHEC_COMPENSE = "ECHEC_COMPENSE"      # échec, effets entièrement défaits
ECHEC_PARTIEL = "ECHEC_PARTIEL"        # échec, compensation incomplète
ECHEC = "ECHEC"                        # échec sans effet à compenser
ANNULE = "ANNULE"                      # annulé par le voyageur, places rendues
EXPIRE = "EXPIRE"                      # abandonné : délai de vie dépassé

ETATS_WORKFLOW = (CREE, EN_COURS, PLACES_BLOQUEES, CONFIRME, ECHEC_COMPENSE,
                  ECHEC_PARTIEL, ECHEC, ANNULE, EXPIRE)

#: États terminaux : plus aucune action automatique n'est entreprise.
ETATS_TERMINAUX = (CONFIRME, ECHEC_COMPENSE, ECHEC, ANNULE, EXPIRE)

#: États dans lesquels des places peuvent encore être détenues par une
#: station, et donc être rendues par une annulation.
ETATS_AVEC_PLACES = (CREE, EN_COURS, PLACES_BLOQUEES, CONFIRME, ECHEC_PARTIEL)

#: États dont la reprise après redémarrage doit s'occuper.
ETATS_A_REPRENDRE = (CREE, EN_COURS, PLACES_BLOQUEES, ECHEC_PARTIEL)

# --------------------------------------------------------------------------- #
# États d'une étape
# --------------------------------------------------------------------------- #
A_FAIRE = "A_FAIRE"
ETAPE_EN_COURS = "EN_COURS"
REUSSIE = "REUSSIE"
ECHOUEE = "ECHOUEE"
COMPENSEE = "COMPENSEE"
COMPENSATION_IMPOSSIBLE = "COMPENSATION_IMPOSSIBLE"
IGNOREE = "IGNOREE"

ETATS_ETAPE = (A_FAIRE, ETAPE_EN_COURS, REUSSIE, ECHOUEE, COMPENSEE,
               COMPENSATION_IMPOSSIBLE, IGNOREE)

# --------------------------------------------------------------------------- #
# Actions
# --------------------------------------------------------------------------- #
RESERVER = "RESERVER"      # étape avançante : bloque une place
CONFIRMER = "CONFIRMER"    # étape avançante : rend la réservation ferme
ANNULER = "ANNULER"        # transaction compensatoire

#: Compensation associée à chaque action avançante.
COMPENSATION = {RESERVER: ANNULER, CONFIRMER: ANNULER}

# --------------------------------------------------------------------------- #
# État de la compensation d'un workflow
# --------------------------------------------------------------------------- #
NON_REQUISE = "NON_REQUISE"
REUSSIE_TOTALE = "REUSSIE"
PARTIELLE = "PARTIELLE"
IMPOSSIBLE = "IMPOSSIBLE"


@dataclass
class Etape:
    """Une action élémentaire sur une station, et sa compensation."""

    rang: int
    station_id: str
    protocole: str
    operation: str
    action: str
    etat: str = A_FAIRE
    id: Optional[int] = None
    cle_idempotence: Optional[str] = None
    requete: dict[str, Any] = field(default_factory=dict)
    reponse: dict[str, Any] = field(default_factory=dict)
    reference_station: Optional[str] = None
    tentatives: int = 0
    duree_ms: Optional[float] = None
    erreur_cause: Optional[str] = None
    erreur_message: Optional[str] = None
    cree_le: Optional[str] = None
    maj_le: Optional[str] = None

    @property
    def compensable(self) -> bool:
        """Vrai si l'étape a produit un effet qu'il faut défaire."""
        return self.etat == REUSSIE and self.reference_station is not None

    def dict(self) -> dict[str, Any]:
        donnees = asdict(self)
        donnees["compensable"] = self.compensable
        donnees["compensation"] = COMPENSATION.get(self.action)
        return donnees


@dataclass
class Workflow:
    """Une demande de voyage orchestrée de bout en bout."""

    id: str
    correlation_id: str
    type: str                       # DIRECT | COMPOSE
    etat: str
    nom_passager: str
    nb_places: int
    ville_depart: str
    ville_arrivee: str
    itineraire: dict[str, Any]
    etapes: list[Etape] = field(default_factory=list)
    cle_idempotence: Optional[str] = None
    voyageur_id: Optional[int] = None
    telephone: Optional[str] = None
    resultat: dict[str, Any] = field(default_factory=dict)
    echec_code: Optional[str] = None
    echec_message: Optional[str] = None
    compensation_etat: Optional[str] = None
    cree_le: Optional[str] = None
    maj_le: Optional[str] = None
    echeance_le: Optional[str] = None
    termine_le: Optional[str] = None

    @property
    def termine(self) -> bool:
        return self.etat in ETATS_TERMINAUX

    @property
    def reussi(self) -> bool:
        return self.etat == CONFIRME

    @property
    def annulable(self) -> bool:
        """Le voyageur peut-il encore rendre ses places ?

        À ne pas confondre avec ``termine``, qui dit seulement que
        l'orchestration n'a plus d'étape à exécuter : un voyage confirmé est
        terminé en ce sens, et pourtant les places sont bien détenues par les
        stations et peuvent être rendues. Seuls les états où plus rien n'est
        détenu font exception.
        """
        return self.etat in ETATS_AVEC_PLACES

    def etapes_a_compenser(self) -> list[Etape]:
        """Étapes à défaire, en ordre inverse d'exécution.

        La compensation remonte la chaîne : la dernière place obtenue est la
        première rendue, ce qui évite de laisser un segment isolé réservé.
        """
        return sorted((e for e in self.etapes if e.compensable),
                      key=lambda e: e.rang, reverse=True)

    def reservations(self) -> list[str]:
        """Codes de réservation obtenus auprès des stations."""
        codes: list[str] = []
        for etape in sorted(self.etapes, key=lambda e: e.rang):
            if etape.reference_station and etape.reference_station not in codes:
                codes.append(etape.reference_station)
        return codes

    def dict(self, avec_etapes: bool = True) -> dict[str, Any]:
        donnees = {
            "id": self.id,
            "correlation_id": self.correlation_id,
            "cle_idempotence": self.cle_idempotence,
            "type": self.type,
            "etat": self.etat,
            "termine": self.termine,
            "annulable": self.annulable,
            "reussi": self.reussi,
            "nom_passager": self.nom_passager,
            "nb_places": self.nb_places,
            "voyageur_id": self.voyageur_id,
            "ville_depart": self.ville_depart,
            "ville_arrivee": self.ville_arrivee,
            "itineraire": self.itineraire,
            "resultat": self.resultat,
            "echec": None if not self.echec_code else {
                "code": self.echec_code, "message": self.echec_message},
            # Aucun état enregistré signifie qu'aucune compensation n'a été
            # nécessaire : l'API le dit, plutôt que de renvoyer un trou.
            "compensation_etat": self.compensation_etat or NON_REQUISE,
            "reservations": self.reservations(),
            "cree_le": self.cree_le,
            "maj_le": self.maj_le,
            "echeance_le": self.echeance_le,
            "termine_le": self.termine_le,
        }
        if avec_etapes:
            donnees["etapes"] = [e.dict() for e in
                                 sorted(self.etapes, key=lambda e: e.rang)]
        return donnees
