# -*- coding: utf-8 -*-
"""Adaptateur SOAP : consommation du service Web de la station de Gafsa.

Le client est construit par Zeep **à partir du WSDL publié par la station**.
Rien n'est codé en dur : les opérations, les types et les contraintes viennent
du contrat récupéré sur le réseau. Si la station modifie son XSD de façon
incompatible, l'appel échoue — ce qui est le comportement attendu d'un
consommateur de services strictement contractuel.

Points notables :

* l'authentification voyage dans un **SOAP Header** typé (élément
  ``Authentification`` du schéma de la station) ;
* les enveloppes réellement émises et reçues sont capturées via un greffon
  Zeep, puis consignées dans le journal technique : le tableau de bord montre
  du XML réel, pas une reconstitution ;
* une ``Fault`` SOAP est traduite en :class:`ErreurStation` de cause
  ``FAUTE_METIER``, en conservant le code métier porté par le détail.
"""
from __future__ import annotations

import threading
from typing import Any, Optional

import requests
from lxml import etree
from requests.exceptions import ConnectionError as ErreurConnexion
from requests.exceptions import ReadTimeout, RequestException, Timeout
from zeep import Client, Plugin, Settings
from zeep.exceptions import Fault, TransportError, XMLSyntaxError
from zeep.exceptions import Error as ErreurZeep
from zeep.exceptions import ValidationError
from zeep.transports import Transport

from app.adaptateurs.base import CLE_ADMIN, JETON, AdaptateurStation, Identite, Resultat
from app.core.catalogue import StationPartenaire
from app.core.errors import ErreurStation
from app.modele.commun import (
    Disponibilite,
    EntreeFile,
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


# --------------------------------------------------------------------------- #
# Capture des enveloppes SOAP réellement échangées
# --------------------------------------------------------------------------- #
class GreffonTrace(Plugin):
    """Greffon Zeep conservant la dernière enveloppe envoyée et reçue."""

    def __init__(self) -> None:
        self._local = threading.local()

    def egress(self, envelope, http_headers, operation, binding_options):
        self._local.requete = etree.tostring(
            envelope, pretty_print=True, encoding="unicode")
        return envelope, http_headers

    def ingress(self, envelope, http_headers, operation):
        self._local.reponse = etree.tostring(
            envelope, pretty_print=True, encoding="unicode")
        return envelope, http_headers

    def prendre(self) -> tuple[Optional[str], Optional[str]]:
        requete = getattr(self._local, "requete", None)
        reponse = getattr(self._local, "reponse", None)
        self._local.requete = None
        self._local.reponse = None
        return requete, reponse


def _texte(valeur: Any) -> Optional[str]:
    """Convertit une valeur du contrat en texte, dates XML comprises."""
    if valeur is None:
        return None
    if hasattr(valeur, "isoformat"):
        return valeur.isoformat()
    return str(valeur)


def _champ(reponse: Any, nom: str) -> Any:
    """Valeur d'un champ de réponse, que le client l'ait déballée ou non.

    Lorsqu'un message de réponse ne contient qu'un seul élément, Zeep renvoie
    directement la valeur de cet élément au lieu de l'objet englobant. Les
    deux formes sont acceptées ici afin que la traduction ne dépende pas de ce
    détail du client SOAP.
    """
    if hasattr(reponse, nom):
        return getattr(reponse, nom)
    return reponse


def _champ_liste(reponse: Any, nom: str) -> list[Any]:
    """Même principe, pour un élément répétable (``maxOccurs="unbounded"``)."""
    valeur = _champ(reponse, nom)
    if valeur is None:
        return []
    return list(valeur) if isinstance(valeur, list) else [valeur]


def _reel(valeur: Any) -> Optional[float]:
    return None if valeur is None else float(valeur)


def _entier(valeur: Any) -> Optional[int]:
    return None if valeur is None else int(valeur)


# --------------------------------------------------------------------------- #
# Adaptateur
# --------------------------------------------------------------------------- #
class AdaptateurSoap(AdaptateurStation):
    """Traduit le contrat SOAP d'une station vers le modèle commun."""

    #: Clients Zeep mis en cache par station : le WSDL n'est téléchargé et
    #: analysé qu'une fois par processus.
    _clients: dict[str, tuple[Client, GreffonTrace, Any]] = {}
    _verrou = threading.Lock()

    def __init__(self, station: StationPartenaire,
                 identite: Optional[Identite] = None) -> None:
        super().__init__(station, identite)
        self._client, self._trace, self._service = self._obtenir_client()

    # ------------------------------------------------------------------ #
    # Construction du client à partir du WSDL publié
    # ------------------------------------------------------------------ #
    def _obtenir_client(self) -> tuple[Client, GreffonTrace, Any]:
        with AdaptateurSoap._verrou:
            existant = AdaptateurSoap._clients.get(self.station.id)
            if existant is not None:
                return existant

        politique = self.station.politique
        session = requests.Session()
        transport = Transport(
            session=session,
            timeout=politique.delai_connexion_s,          # connexion + WSDL
            operation_timeout=politique.delai_lecture_s,   # réponse métier
        )
        trace = GreffonTrace()
        try:
            client = Client(
                wsdl=self.station.adresse_contrat,
                transport=transport,
                plugins=[trace],
                settings=Settings(strict=True, xml_huge_tree=False,
                                  raw_response=False),
            )
        except (ErreurConnexion, Timeout) as erreur:
            raise ErreurStation(
                self.station.id, "ChargementWSDL", "INJOIGNABLE",
                f"Contrat WSDL inaccessible à l'adresse "
                f"{self.station.adresse_contrat} : la station est-elle démarrée ? "
                f"({type(erreur).__name__})") from erreur
        except (ErreurZeep, RequestException) as erreur:
            raise ErreurStation(
                self.station.id, "ChargementWSDL", "REPONSE_INVALIDE",
                f"Contrat WSDL illisible ou incompatible : {erreur}") from erreur

        service = self._lier(client)
        with AdaptateurSoap._verrou:
            AdaptateurSoap._clients[self.station.id] = (client, trace, service)
        return client, trace, service

    def _lier(self, client: Client) -> Any:
        """Sélectionne la liaison du WSDL que le catalogue désigne.

        La station de Gafsa ne publie qu'une seule liaison, en SOAP 1.1, et
        c'est voulu : un contrat sans ambiguïté de protocole. Mais un WSDL
        peut en publier plusieurs, et laisser le client prendre la première
        venue rendrait le protocole effectif dépendant de l'ordre des
        éléments du contrat. La liaison attendue est donc nommée dans
        ``stations.yaml``, et son absence du WSDL est une erreur explicite
        plutôt qu'un repli silencieux.
        """
        if not self.station.port_wsdl:
            return client.service
        try:
            return client.bind(self.station.service_wsdl, self.station.port_wsdl)
        except (ErreurZeep, KeyError, ValueError) as erreur:
            disponibles = []
            for nom_service, service in client.wsdl.services.items():
                for nom_port in service.ports:
                    disponibles.append(f"{nom_service}/{nom_port}")
            raise ErreurStation(
                self.station.id, "ChargementWSDL", "REPONSE_INVALIDE",
                f"Liaison « {self.station.service_wsdl}/"
                f"{self.station.port_wsdl} » absente du WSDL publié : "
                f"{erreur}", details={"liaisons_publiees": disponibles}) from erreur

    @classmethod
    def oublier_clients(cls) -> None:
        """Vide le cache des clients (après un redémarrage de station)."""
        with cls._verrou:
            cls._clients.clear()

    # ------------------------------------------------------------------ #
    # En-tête SOAP d'authentification
    # ------------------------------------------------------------------ #
    def _entete(self, correlation_id: Optional[str]) -> Any:
        """Construit l'élément ``Authentification`` du schéma de la station."""
        espace = self.station.espace_noms
        fabrique = self._client.get_element(f"{{{espace}}}Authentification")
        if self.identite.type == JETON:
            return fabrique(jeton=self.identite.valeur, correlationId=correlation_id)
        return fabrique(cleService=self.identite.valeur, correlationId=correlation_id)

    # ------------------------------------------------------------------ #
    # Appel générique d'une opération du contrat
    # ------------------------------------------------------------------ #
    def _appeler(self, operation: str, correlation_id: Optional[str] = None,
                 workflow_id: Optional[str] = None, reprisable: bool = True,
                 **arguments: Any) -> Any:
        """Appelle une opération SOAP et retourne la réponse désérialisée."""

        def execution() -> Resultat:
            entete = self._entete(correlation_id)
            try:
                reponse = self._service[operation](
                    _soapheaders=[entete], **arguments)
            except Fault as faute:
                requete, brute = self._trace.prendre()
                code, message, details = self._detail_faute(faute)
                raise ErreurStation(
                    self.station.id, operation, "FAUTE_METIER",
                    message or str(faute), code_station=code,
                    details={**details, "requete_brute": requete,
                             "reponse_brute": brute},
                    correlation_id=correlation_id) from faute
            except ReadTimeout as erreur:
                requete, brute = self._trace.prendre()
                raise ErreurStation(
                    self.station.id, operation, "DELAI_DEPASSE",
                    f"La station n'a pas répondu dans le délai de "
                    f"{self.station.politique.delai_lecture_s} s.",
                    details={"requete_brute": requete},
                    correlation_id=correlation_id) from erreur
            except (ErreurConnexion, Timeout) as erreur:
                requete, _ = self._trace.prendre()
                raise ErreurStation(
                    self.station.id, operation, "INJOIGNABLE",
                    f"Service SOAP injoignable à l'adresse "
                    f"{self.station.adresse_service} ({type(erreur).__name__}).",
                    details={"requete_brute": requete},
                    correlation_id=correlation_id) from erreur
            except TransportError as erreur:
                requete, brute = self._trace.prendre()
                cause = ("ERREUR_SERVEUR" if (erreur.status_code or 500) >= 500
                         else "FAUTE_METIER")
                raise ErreurStation(
                    self.station.id, operation, cause,
                    f"Réponse HTTP {erreur.status_code} du service SOAP.",
                    statut_http=erreur.status_code,
                    details={"requete_brute": requete, "reponse_brute": brute},
                    correlation_id=correlation_id) from erreur
            except (XMLSyntaxError, ValidationError) as erreur:
                requete, brute = self._trace.prendre()
                raise ErreurStation(
                    self.station.id, operation, "REPONSE_INVALIDE",
                    f"Message SOAP non conforme au contrat : {erreur}",
                    details={"requete_brute": requete, "reponse_brute": brute},
                    correlation_id=correlation_id) from erreur
            except ErreurZeep as erreur:
                requete, brute = self._trace.prendre()
                raise ErreurStation(
                    self.station.id, operation, "REPONSE_INVALIDE",
                    f"Échange SOAP invalide : {erreur}",
                    details={"requete_brute": requete, "reponse_brute": brute},
                    correlation_id=correlation_id) from erreur

            requete, brute = self._trace.prendre()
            return Resultat(valeur=reponse, requete_brute=requete,
                            reponse_brute=brute, statut_http=200)

        return self.executer(operation, execution, correlation_id=correlation_id,
                             workflow_id=workflow_id, reprisable=reprisable)

    def _detail_faute(self, faute: Fault) -> tuple[Optional[str], str, dict[str, Any]]:
        """Extrait le code métier du détail d'une SOAP Fault."""
        code: Optional[str] = None
        message = faute.message or str(faute)
        details: dict[str, Any] = {"faultcode": str(faute.code)
                                   if faute.code else None}
        element = faute.detail
        if element is not None:
            for enfant in element.iter():
                nom = etree.QName(enfant).localname
                if nom == "code" and enfant.text:
                    code = enfant.text.strip()
                elif nom == "message" and enfant.text:
                    message = enfant.text.strip()
                elif nom == "details" and enfant.text:
                    details["details_station"] = enfant.text.strip()
        return code, message, details

    # ------------------------------------------------------------------ #
    # Traductions contrat SOAP -> modèle commun
    # ------------------------------------------------------------------ #
    def _disponibilite(self, source: Any) -> Disponibilite:
        return Disponibilite(
            louage_id=self.identifiant_global(source.louageId),
            places_capacite=int(source.placesCapacite),
            places_libres=int(source.placesLibres),
            places_bloquees=int(source.placesBloquees),
            places_reservees=int(source.placesReservees),
            places_occupees=int(source.placesOccupees),
            quota_en_ligne_restant=int(source.quotaEnLigneRestant),
            reservable=bool(source.reservable),
            etat=str(source.etat),
        )

    def _louage(self, source: Any) -> Louage:
        return Louage(
            id=self.identifiant_global(source.id),
            station_id=str(source.stationId),
            vehicule_id=int(source.vehiculeId),
            immatriculation=str(source.immatriculation),
            modele=str(source.modele),
            chauffeur_nom=_texte(source.chauffeurNom),
            destination=str(source.destination),
            ville_depart=str(source.villeDepart),
            etat=str(source.etat),
            position_file=int(source.positionFile),
            tarif_dt=float(source.tarifDt),
            duree_minutes=int(source.dureeMinutes),
            disponibilite=self._disponibilite(source.disponibilite),
            cree_le=_texte(source.creeLe) or "",
            remplissage_debut_le=_texte(source.remplissageDebutLe),
            depart_le=_texte(source.departLe),
            arrivee_le=_texte(source.arriveeLe),
        )

    def _trajet(self, source: Any) -> Trajet:
        return Trajet(
            id=self.identifiant_global(source.id),
            station_id=str(source.stationId),
            ville_depart=str(source.villeDepart),
            ville_arrivee=str(source.villeArrivee),
            distance_km=float(source.distanceKm),
            duree_minutes=int(source.dureeMinutes),
            tarif_dt=float(source.tarifDt),
            louages_en_file=int(source.louagesEnFile),
            places_disponibles_immediates=int(source.placesDisponiblesImmediates),
        )

    def _reservation(self, source: Any) -> Reservation:
        return Reservation(
            code=str(source.code),
            station_id=str(source.stationId),
            louage_id=self.identifiant_global(source.louageId),
            destination=str(source.destination),
            ville_depart=str(source.villeDepart),
            nom_passager=str(source.nomPassager),
            nb_places=int(source.nbPlaces),
            etat=str(source.etat),
            source=str(source.source),
            tarif_total_dt=float(source.tarifTotalDt),
            cree_le=_texte(source.creeLe) or "",
            expire_le=_texte(source.expireLe),
            confirme_le=_texte(source.confirmeLe),
            checkin_le=_texte(source.checkinLe),
            cloture_le=_texte(source.clotureLe),
            motif=_texte(source.motif),
            correlation_id=_texte(source.correlationId),
        )

    # ------------------------------------------------------------------ #
    # Consultation
    # ------------------------------------------------------------------ #
    def sante(self, correlation_id: Optional[str] = None) -> SanteStation:
        reponse = self._appeler("GetSante", correlation_id=correlation_id)
        version = str(reponse.versionContrat)
        horloge = reponse.horloge
        return SanteStation(
            station_id=str(reponse.stationId),
            station_nom=str(reponse.stationNom),
            ville=str(reponse.ville),
            protocole=str(reponse.protocole),
            statut=str(reponse.statut),
            version_contrat=version,
            joignable=True,
            louages_actifs=_entier(reponse.louagesActifs),
            evenements_en_attente=_entier(reponse.evenementsEnAttente),
            base_de_donnees=_texte(reponse.baseDeDonnees),
            horloge={
                "mode": _texte(horloge.mode),
                "vitesse": _reel(horloge.vitesse),
                "reference_simulee": _texte(horloge.referenceSimulee),
                "maintenant": _texte(horloge.maintenant),
            } if horloge is not None else None,
            contrat_compatible=(version == self.station.version_contrat_attendue),
        )

    def trajets(self, correlation_id: Optional[str] = None) -> list[Trajet]:
        reponse = self._appeler("GetTrajets", correlation_id=correlation_id)
        return [self._trajet(t) for t in _champ_liste(reponse, "trajet")]

    def louages(self, destination: Optional[str] = None,
                actifs_seulement: bool = True,
                correlation_id: Optional[str] = None) -> list[Louage]:
        reponse = self._appeler("GetLouages", correlation_id=correlation_id,
                                destination=destination,
                                actifsSeulement=actifs_seulement)
        return [self._louage(l) for l in _champ_liste(reponse, "louage")]

    def disponibilite(self, louage_id: str,
                      correlation_id: Optional[str] = None) -> Disponibilite:
        reponse = self._appeler("GetDisponibilite", correlation_id=correlation_id,
                                louageId=self.identifiant_local(louage_id))
        return self._disponibilite(_champ(reponse, "disponibilite"))

    def tarifs(self, destination: Optional[str] = None,
               correlation_id: Optional[str] = None) -> list[Tarif]:
        reponse = self._appeler("GetTarif", correlation_id=correlation_id,
                                destination=destination)
        return [Tarif(station_id=str(t.stationId), ville_depart=str(t.villeDepart),
                      ville_arrivee=str(t.villeArrivee), tarif_dt=float(t.tarifDt),
                      distance_km=float(t.distanceKm),
                      duree_minutes=int(t.dureeMinutes), devise=str(t.devise))
                for t in _champ_liste(reponse, "tarif")]

    def files_attente(self, destination: Optional[str] = None,
                      correlation_id: Optional[str] = None) -> list[FileAttente]:
        reponse = self._appeler("GetOrdreDepart", correlation_id=correlation_id,
                                destination=destination)
        files: list[FileAttente] = []
        for ordre in _champ_liste(reponse, "ordreDepart"):
            files.append(FileAttente(
                station_id=self.station.id,
                destination=str(ordre.destination),
                ville_depart=str(ordre.villeDepart),
                tarif_dt=float(ordre.tarifDt),
                duree_minutes=int(ordre.dureeMinutes),
                file=[EntreeFile(
                    rang=int(e.rang),
                    louage_id=self.identifiant_global(e.louageId),
                    immatriculation=str(e.immatriculation),
                    etat=str(e.etat),
                    places_libres=int(e.placesLibres),
                    places_occupees=int(e.placesOccupees),
                    capacite=int(e.capacite),
                ) for e in (ordre.file or [])],
            ))
        return files

    def estimation(self, louage_id: str,
                   correlation_id: Optional[str] = None) -> EstimationAttente:
        reponse = self._appeler("GetEstimationAttente", correlation_id=correlation_id,
                                louageId=self.identifiant_local(louage_id))
        source = _champ(reponse, "estimation")
        return EstimationAttente(
            louage_id=self.identifiant_global(source.louageId),
            destination=str(source.destination),
            places_manquantes=int(source.placesManquantes),
            qualite=str(source.qualite),
            methode=str(source.methode),
            observations=int(source.observations),
            explication=str(source.explication),
            taux_arrivee_par_heure=_reel(source.tauxArriveeParHeure),
            minutes_estimees=_reel(source.minutesEstimees),
            minutes_min=_reel(source.minutesMin),
            minutes_max=_reel(source.minutesMax),
        )

    def historique_departs(self, destination: Optional[str] = None,
                           limite: int = 50,
                           correlation_id: Optional[str] = None
                           ) -> list[HistoriqueDepart]:
        reponse = self._appeler("GetHistoriqueDeparts", correlation_id=correlation_id,
                                destination=destination, limite=limite)
        return [HistoriqueDepart(
            id=int(d.id),
            station_id=self.station.id,
            destination=str(d.destination),
            depart_le=_texte(d.departLe) or "",
            nb_passagers=int(d.nbPassagers),
            capacite=int(d.capacite),
            taux_occupation=float(d.tauxOccupation),
            jour_semaine=int(d.jourSemaine),
            creneau_heure=int(d.creneauHeure),
            origine=str(d.origine),
            immatriculation=_texte(d.immatriculation),
            arrivee_le=_texte(d.arriveeLe),
            duree_remplissage_minutes=_reel(d.dureeRemplissageMinutes),
        ) for d in _champ_liste(reponse, "depart")]

    # ------------------------------------------------------------------ #
    # Réservations
    # ------------------------------------------------------------------ #
    def reserver(self, louage_id: str, nom_passager: str, nb_places: int = 1,
                 telephone: Optional[str] = None,
                 source: str = "EN_LIGNE",
                 correlation_id: Optional[str] = None,
                 cle_idempotence: Optional[str] = None,
                 workflow_id: Optional[str] = None) -> ResultatReservation:
        # Sans clé d'idempotence, une reprise risquerait de bloquer deux fois
        # des places : l'appel n'est alors tenté qu'une seule fois.
        reponse = self._appeler(
            "ReserverPlace", correlation_id=correlation_id,
            workflow_id=workflow_id, reprisable=bool(cle_idempotence),
            louageId=self.identifiant_local(louage_id),
            nomPassager=nom_passager, telephone=telephone, nbPlaces=nb_places,
            source=source, correlationId=correlation_id,
            cleIdempotence=cle_idempotence)
        return ResultatReservation(
            reservation=self._reservation(reponse.reservation),
            deja_existante=bool(reponse.dejaExistante))

    def reservation(self, code: str,
                    correlation_id: Optional[str] = None) -> Reservation:
        reponse = self._appeler("GetReservation", correlation_id=correlation_id,
                                code=code)
        return self._reservation(_champ(reponse, "reservation"))

    def confirmer(self, code: str, correlation_id: Optional[str] = None,
                  workflow_id: Optional[str] = None) -> Reservation:
        reponse = self._appeler("ConfirmerReservation", correlation_id=correlation_id,
                                workflow_id=workflow_id, code=code)
        return self._reservation(_champ(reponse, "reservation"))

    def annuler(self, code: str, motif: Optional[str] = None,
                correlation_id: Optional[str] = None,
                workflow_id: Optional[str] = None) -> Reservation:
        reponse = self._appeler("AnnulerReservation", correlation_id=correlation_id,
                                workflow_id=workflow_id, code=code, motif=motif)
        return self._reservation(_champ(reponse, "reservation"))

    def check_in(self, code: str, correlation_id: Optional[str] = None,
                 workflow_id: Optional[str] = None) -> Reservation:
        reponse = self._appeler("CheckInPassager", correlation_id=correlation_id,
                                workflow_id=workflow_id, code=code)
        return self._reservation(_champ(reponse, "reservation"))

    # ------------------------------------------------------------------ #
    # Exploitation
    # ------------------------------------------------------------------ #
    def enregistrer_passager(self, louage_id: str, nom: str, nb_places: int = 1,
                             correlation_id: Optional[str] = None) -> dict[str, Any]:
        reponse = self._appeler("EnregistrerPassager", correlation_id=correlation_id,
                                reprisable=False,
                                louageId=self.identifiant_local(louage_id),
                                nom=nom, nbPlaces=nb_places)
        passager = _champ(reponse, "passager")
        return {
            "id": int(passager.id),
            "louage_id": self.identifiant_global(passager.louageId),
            "nom": str(passager.nom),
            "nb_places": int(passager.nbPlaces),
            "origine": str(passager.origine),
            "enregistre_le": _texte(passager.enregistreLe),
        }

    def confirmer_depart(self, louage_id: str, force: bool = False,
                         motif: Optional[str] = None,
                         correlation_id: Optional[str] = None) -> dict[str, Any]:
        reponse = self._appeler("ConfirmerDepart", correlation_id=correlation_id,
                                reprisable=False,
                                louageId=self.identifiant_local(louage_id),
                                force=force, motif=motif)
        louage = self._louage(reponse.louage)
        return {
            "louage": louage.dict(),
            "louage_id": louage.id,
            "etat": louage.etat,
            "depart_le": louage.depart_le,
            "nb_passagers": louage.disponibilite.places_occupees,
            "reservations_liberees": [str(c) for c in (reponse.reservationLiberee or [])],
            "louage_suivant": (self.identifiant_global(reponse.louageSuivant)
                               if reponse.louageSuivant else None),
            "duree_remplissage_minutes": _reel(reponse.dureeRemplissageMinutes),
        }

    def confirmer_arrivee(self, louage_id: str,
                          correlation_id: Optional[str] = None) -> dict[str, Any]:
        reponse = self._appeler("ConfirmerArrivee", correlation_id=correlation_id,
                                reprisable=False,
                                louageId=self.identifiant_local(louage_id))
        louage = self._louage(_champ(reponse, "louage"))
        return {
            "louage": louage.dict(),
            "louage_id": louage.id,
            "etat": louage.etat,
            "arrivee_le": louage.arrivee_le,
        }

    def regler_horloge(self, reference_simulee: Optional[str], vitesse: float = 1.0,
                       correlation_id: Optional[str] = None) -> dict[str, Any]:
        if self.identite.type != CLE_ADMIN:
            adaptateur = self.avec_identite(Identite(
                CLE_ADMIN, self.station.authentification_admin().cle()))
            return adaptateur.regler_horloge(reference_simulee, vitesse,
                                             correlation_id)
        reponse = self._appeler("ReglerHorloge", correlation_id=correlation_id,
                                reprisable=False,
                                referenceSimulee=reference_simulee, vitesse=vitesse)
        horloge = _champ(reponse, "horloge")
        return {
            "mode": str(horloge.mode),
            "vitesse": _reel(horloge.vitesse),
            "reference_simulee": _texte(horloge.referenceSimulee),
            "maintenant": _texte(horloge.maintenant),
        }

    def balayer_expirations(self,
                            correlation_id: Optional[str] = None) -> list[str]:
        if self.identite.type != CLE_ADMIN:
            adaptateur = self.avec_identite(Identite(
                CLE_ADMIN, self.station.authentification_admin().cle()))
            return adaptateur.balayer_expirations(correlation_id)
        reponse = self._appeler("BalayerExpirations", correlation_id=correlation_id,
                                reprisable=False)
        return [str(code) for code in _champ_liste(reponse, "code")]

    # ------------------------------------------------------------------ #
    # Contrat
    # ------------------------------------------------------------------ #
    def telecharger_contrat(self) -> tuple[str, str]:
        adresse = self.station.adresse_contrat
        try:
            reponse = requests.get(
                adresse, timeout=self.station.politique.delai_lecture_s)
            reponse.raise_for_status()
        except RequestException as erreur:
            raise ErreurStation(
                self.station.id, "TelechargerWSDL", "INJOIGNABLE",
                f"WSDL inaccessible à l'adresse {adresse} : {erreur}") from erreur
        return reponse.headers.get("Content-Type", "text/xml"), reponse.text
