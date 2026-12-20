# -*- coding: utf-8 -*-
"""Interface commune des adaptateurs de stations (patron Adaptateur).

Chaque station partenaire expose son propre contrat technique. Pour que
l'orchestrateur n'en dépende pas, un adaptateur par protocole traduit ce
contrat vers l'interface :class:`AdaptateurStation` et vers le modèle commun.

L'adaptateur porte aussi tout ce qui rend un appel distant acceptable en
production :

* le délai d'attente issu du catalogue ;
* un nombre **borné** de reprises, avec recul exponentiel, et uniquement pour
  les causes qui peuvent réussir à la tentative suivante ;
* un disjoncteur par station, qui cesse d'appeler une station manifestement
  arrêtée au lieu d'attendre le délai à chaque fois ;
* la journalisation de chaque échange réel, avec sa durée mesurée.

Aucune réponse n'est jamais fabriquée ici : si la station ne répond pas,
l'adaptateur lève :class:`~app.core.errors.ErreurStation`.
"""
from __future__ import annotations

import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Callable, Optional

from app.core import clock, journal
from app.core.catalogue import StationPartenaire
from app.core.errors import ErreurStation
from app.modele.commun import (
    Disponibilite,
    EstimationAttente,
    FileAttente,
    HistoriqueDepart,
    Louage,
    Reservation,
    ResultatReservation,
    SanteStation,
    Tarif,
    Trajet,
)

#: Types d'identité présentables à une station.
CLE_SERVICE = "CLE_SERVICE"
CLE_ADMIN = "CLE_ADMIN"
JETON = "JETON"


@dataclass(frozen=True)
class Identite:
    """Identité présentée à la station lors d'un appel.

    ``CLE_SERVICE`` est l'identité normale de LouageConnect en tant que
    consommateur de services. ``CLE_ADMIN`` ne sert qu'aux opérations
    d'exploitation (horloge de simulation, réinitialisation). ``JETON`` permet
    au simulateur d'agir comme un agent de la station.
    """

    type: str
    valeur: str


@dataclass
class Resultat:
    """Ce qu'un appel de bas niveau rapporte, avant traduction métier."""

    valeur: Any
    requete_brute: Optional[str] = None
    reponse_brute: Optional[str] = None
    statut_http: Optional[int] = None


class Disjoncteur:
    """Disjoncteur par station : évite d'attendre un partenaire arrêté.

    Après ``seuil`` échecs techniques consécutifs, les appels sont refusés
    immédiatement pendant ``duree`` secondes. Un appel réussi referme le
    circuit. Les refus métier (SOAP Fault fonctionnelle, HTTP 4xx) ne comptent
    pas : la station fonctionne, c'est la demande qui est refusée.
    """

    def __init__(self, seuil: int, duree_s: float) -> None:
        self.seuil = max(1, seuil)
        self.duree_s = duree_s
        self._echecs = 0
        self._ouvert_jusqua: Optional[float] = None
        self._verrou = threading.Lock()

    @property
    def ouvert(self) -> bool:
        with self._verrou:
            if self._ouvert_jusqua is None:
                return False
            if time.monotonic() >= self._ouvert_jusqua:
                self._ouvert_jusqua = None
                self._echecs = 0
                return False
            return True

    def secondes_restantes(self) -> float:
        with self._verrou:
            if self._ouvert_jusqua is None:
                return 0.0
            return max(0.0, self._ouvert_jusqua - time.monotonic())

    def succes(self) -> None:
        with self._verrou:
            self._echecs = 0
            self._ouvert_jusqua = None

    def echec(self) -> None:
        with self._verrou:
            self._echecs += 1
            if self._echecs >= self.seuil:
                self._ouvert_jusqua = time.monotonic() + self.duree_s

    def etat(self) -> dict[str, Any]:
        with self._verrou:
            ouvert = (self._ouvert_jusqua is not None
                      and time.monotonic() < self._ouvert_jusqua)
            return {
                "etat": "OUVERT" if ouvert else "FERME",
                "echecs_consecutifs": self._echecs,
                "seuil": self.seuil,
                "reouverture_dans_s": round(
                    max(0.0, self._ouvert_jusqua - time.monotonic()), 2)
                if ouvert and self._ouvert_jusqua else 0.0,
            }

    def reinitialiser(self) -> None:
        with self._verrou:
            self._echecs = 0
            self._ouvert_jusqua = None


_disjoncteurs: dict[str, Disjoncteur] = {}
_verrou_disjoncteurs = threading.Lock()


def disjoncteur_de(station: StationPartenaire) -> Disjoncteur:
    """Disjoncteur partagé par tous les adaptateurs d'une même station."""
    with _verrou_disjoncteurs:
        existant = _disjoncteurs.get(station.id)
        if existant is None:
            existant = Disjoncteur(station.politique.seuil_disjoncteur,
                                   station.politique.duree_disjoncteur_s)
            _disjoncteurs[station.id] = existant
        return existant


def etat_disjoncteurs() -> dict[str, dict[str, Any]]:
    with _verrou_disjoncteurs:
        return {identifiant: d.etat() for identifiant, d in _disjoncteurs.items()}


def reinitialiser_disjoncteurs() -> None:
    with _verrou_disjoncteurs:
        for disjoncteur in _disjoncteurs.values():
            disjoncteur.reinitialiser()


class AdaptateurStation(ABC):
    """Contrat que l'orchestrateur voit, quel que soit le protocole réel."""

    def __init__(self, station: StationPartenaire,
                 identite: Optional[Identite] = None) -> None:
        self.station = station
        self.identite = identite or Identite(
            CLE_SERVICE, station.authentification.cle())
        self.disjoncteur = disjoncteur_de(station)

    # ------------------------------------------------------------------ #
    # Identité
    # ------------------------------------------------------------------ #
    @property
    def station_id(self) -> str:
        return self.station.id

    @property
    def protocole(self) -> str:
        return self.station.protocole

    def avec_identite(self, identite: Identite) -> "AdaptateurStation":
        """Nouvel adaptateur sur la même station, avec une autre identité."""
        return type(self)(self.station, identite)

    def identifiant_global(self, identifiant: Any) -> str:
        texte = str(identifiant)
        if ":" in texte:
            return texte
        return self.station.identifiant_global(texte)

    def identifiant_local(self, identifiant_global: Any) -> str:
        texte = str(identifiant_global)
        return texte.split(":", 1)[1] if ":" in texte else texte

    # ------------------------------------------------------------------ #
    # Exécution encadrée des appels distants
    # ------------------------------------------------------------------ #
    def executer(self, operation: str, appel: Callable[[], Resultat], *,
                 correlation_id: Optional[str] = None,
                 workflow_id: Optional[str] = None,
                 reprisable: bool = True,
                 adresse: Optional[str] = None) -> Any:
        """Exécute un appel distant avec délais, reprises bornées et journal.

        ``reprisable`` doit rester faux pour une opération qui modifie l'état
        d'une station sans clé d'idempotence : mieux vaut une erreur franche
        qu'une double réservation.
        """
        politique = self.station.politique
        adresse = adresse or self.station.adresse_service

        if self.disjoncteur.ouvert:
            attente = round(self.disjoncteur.secondes_restantes(), 1)
            erreur = ErreurStation(
                self.station_id, operation, "CIRCUIT_OUVERT",
                f"La station « {self.station.nom} » est considérée "
                f"indisponible : nouvel essai dans {attente} s.",
                details={"reouverture_dans_s": attente},
                correlation_id=correlation_id)
            journal.enregistrer(
                self.station_id, self.protocole, operation, adresse,
                succes=False, duree_ms=0.0, correlation_id=correlation_id,
                workflow_id=workflow_id, cause="CIRCUIT_OUVERT",
                message=erreur.message)
            raise erreur

        tentatives_max = politique.tentatives_max if reprisable else 1
        derniere: Optional[ErreurStation] = None

        for tentative in range(1, tentatives_max + 1):
            depart = time.perf_counter()
            try:
                resultat = appel()
            except ErreurStation as erreur:
                duree_ms = (time.perf_counter() - depart) * 1000
                erreur.correlation_id = erreur.correlation_id or correlation_id
                journal.enregistrer(
                    self.station_id, self.protocole, operation, adresse,
                    succes=False, duree_ms=duree_ms, tentative=tentative,
                    correlation_id=correlation_id, workflow_id=workflow_id,
                    statut_http=erreur.statut_http, cause=erreur.cause,
                    code_station=erreur.code_station, message=erreur.message,
                    requete_brute=erreur.details.get("requete_brute"),
                    reponse_brute=erreur.details.get("reponse_brute"))
                erreur.details.pop("requete_brute", None)
                erreur.details.pop("reponse_brute", None)

                if erreur.cause == "FAUTE_METIER":
                    # La station a répondu : son refus est définitif.
                    self.disjoncteur.succes()
                    raise
                self.disjoncteur.echec()
                derniere = erreur
                if not erreur.reprisable or tentative >= tentatives_max:
                    raise
                time.sleep(politique.attente(tentative))
                continue

            duree_ms = (time.perf_counter() - depart) * 1000
            self.disjoncteur.succes()
            journal.enregistrer(
                self.station_id, self.protocole, operation, adresse,
                succes=True, duree_ms=duree_ms, tentative=tentative,
                correlation_id=correlation_id, workflow_id=workflow_id,
                statut_http=resultat.statut_http,
                requete_brute=resultat.requete_brute,
                reponse_brute=resultat.reponse_brute)
            return resultat.valeur

        raise derniere or ErreurStation(
            self.station_id, operation, "ERREUR_SERVEUR",
            "Appel épuisé sans réponse exploitable.",
            correlation_id=correlation_id)

    # ------------------------------------------------------------------ #
    # Contrat métier commun — consultation
    # ------------------------------------------------------------------ #
    @abstractmethod
    def sante(self, correlation_id: Optional[str] = None) -> SanteStation:
        """État de santé de la station et version de contrat annoncée."""

    @abstractmethod
    def trajets(self, correlation_id: Optional[str] = None) -> list[Trajet]:
        """Liaisons desservies par la station (arêtes du graphe)."""

    @abstractmethod
    def louages(self, destination: Optional[str] = None,
                actifs_seulement: bool = True,
                correlation_id: Optional[str] = None) -> list[Louage]:
        """Louages de la station, filtrés par destination si demandé."""

    @abstractmethod
    def disponibilite(self, louage_id: str,
                      correlation_id: Optional[str] = None) -> Disponibilite:
        """Comptabilité des places d'un louage donné."""

    @abstractmethod
    def tarifs(self, destination: Optional[str] = None,
               correlation_id: Optional[str] = None) -> list[Tarif]:
        """Tarifs publiés par la station."""

    @abstractmethod
    def files_attente(self, destination: Optional[str] = None,
                      correlation_id: Optional[str] = None) -> list[FileAttente]:
        """Ordre de départ des louages, par destination."""

    @abstractmethod
    def estimation(self, louage_id: str,
                   correlation_id: Optional[str] = None) -> EstimationAttente:
        """Estimation statistique du temps de remplissage, calculée par la station."""

    @abstractmethod
    def historique_departs(self, destination: Optional[str] = None,
                           limite: int = 50,
                           correlation_id: Optional[str] = None
                           ) -> list[HistoriqueDepart]:
        """Départs passés, base des analyses de fréquentation."""

    # ------------------------------------------------------------------ #
    # Contrat métier commun — réservations
    # ------------------------------------------------------------------ #
    @abstractmethod
    def reserver(self, louage_id: str, nom_passager: str, nb_places: int = 1,
                 telephone: Optional[str] = None,
                 source: str = "EN_LIGNE",
                 correlation_id: Optional[str] = None,
                 cle_idempotence: Optional[str] = None,
                 workflow_id: Optional[str] = None) -> ResultatReservation:
        """Bloque des places auprès de la station (étape avançante de la Saga)."""

    @abstractmethod
    def reservation(self, code: str,
                    correlation_id: Optional[str] = None) -> Reservation:
        """État d'une réservation tel que la station le connaît."""

    @abstractmethod
    def confirmer(self, code: str, correlation_id: Optional[str] = None,
                  workflow_id: Optional[str] = None) -> Reservation:
        """Confirme une réservation temporaire."""

    @abstractmethod
    def annuler(self, code: str, motif: Optional[str] = None,
                correlation_id: Optional[str] = None,
                workflow_id: Optional[str] = None) -> Reservation:
        """Annule une réservation (transaction compensatoire de la Saga)."""

    @abstractmethod
    def check_in(self, code: str, correlation_id: Optional[str] = None,
                 workflow_id: Optional[str] = None) -> Reservation:
        """Enregistre la présence du voyageur à la station."""

    # ------------------------------------------------------------------ #
    # Exploitation (identité agent ou administration requise)
    # ------------------------------------------------------------------ #
    @abstractmethod
    def enregistrer_passager(self, louage_id: str, nom: str, nb_places: int = 1,
                             correlation_id: Optional[str] = None) -> dict[str, Any]:
        """Enregistre un voyageur présent physiquement (identité agent)."""

    @abstractmethod
    def confirmer_depart(self, louage_id: str, force: bool = False,
                         motif: Optional[str] = None,
                         correlation_id: Optional[str] = None) -> dict[str, Any]:
        """Fait partir un louage (identité agent)."""

    @abstractmethod
    def confirmer_arrivee(self, louage_id: str,
                          correlation_id: Optional[str] = None) -> dict[str, Any]:
        """Déclare l'arrivée d'un louage (identité agent)."""

    @abstractmethod
    def regler_horloge(self, reference_simulee: Optional[str], vitesse: float = 1.0,
                       correlation_id: Optional[str] = None) -> dict[str, Any]:
        """Cale l'horloge de simulation de la station (identité administration)."""

    @abstractmethod
    def balayer_expirations(self,
                            correlation_id: Optional[str] = None) -> list[str]:
        """Déclenche le balayage des réservations expirées (administration)."""

    # ------------------------------------------------------------------ #
    # Supervision
    # ------------------------------------------------------------------ #
    def sante_degradee(self, erreur: ErreurStation,
                       duree_ms: Optional[float] = None) -> SanteStation:
        """Santé d'une station injoignable, sans masquer l'échec."""
        return SanteStation(
            station_id=self.station_id,
            station_nom=self.station.nom,
            ville=self.station.ville,
            protocole=self.protocole,
            statut="INJOIGNABLE" if erreur.cause != "FAUTE_METIER" else "REFUS",
            version_contrat=self.station.version_contrat_attendue,
            joignable=False,
            duree_appel_ms=duree_ms,
            erreur=erreur.message,
            cause=erreur.cause,
        )

    def contrat(self) -> dict[str, Any]:
        """Références du contrat de service, telles que le catalogue les donne."""
        return {
            "station_id": self.station_id,
            "protocole": self.protocole,
            "adresse_service": self.station.adresse_service,
            "adresse_contrat": self.station.adresse_contrat,
            "adresse_schema": self.station.adresse_schema,
            "adresse_documentation": self.station.adresse_documentation,
            "version_contrat_attendue": self.station.version_contrat_attendue,
            "disjoncteur": self.disjoncteur.etat(),
            "consulte_le": clock.iso(),
        }

    @abstractmethod
    def telecharger_contrat(self) -> tuple[str, str]:
        """Récupère le document de contrat réel (WSDL ou OpenAPI).

        Retourne le couple (type de contenu, texte). Sert à prouver, depuis le
        tableau de bord technique, que le contrat annoncé est bien publié.
        """
