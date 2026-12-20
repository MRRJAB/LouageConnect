# -*- coding: utf-8 -*-
"""Adaptateur REST : consommation du service Web de la station de Sfax.

Client HTTPX sur l'API REST/JSON de la station, dont le contrat est décrit par
un document OpenAPI 3. L'adaptateur respecte la sémantique HTTP de la station :

* ``201`` pour une réservation créée, ``200`` pour un rejeu d'idempotence —
  la différence est remontée telle quelle dans ``deja_existante`` ;
* une erreur ``4xx`` est un refus motivé de la station : cause
  ``FAUTE_METIER``, pas de reprise ;
* une erreur ``5xx``, un délai dépassé ou une connexion refusée sont des
  incidents techniques : cause reprisable.

Le corps JSON réellement envoyé et reçu est consigné dans le journal
technique, comme les enveloppes SOAP de l'autre station : les deux protocoles
sont observables de la même façon.
"""
from __future__ import annotations

import json
from typing import Any, Optional

import httpx

from app.adaptateurs.base import (
    CLE_ADMIN,
    JETON,
    AdaptateurStation,
    Identite,
    Resultat,
)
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


def _reel(valeur: Any) -> Optional[float]:
    return None if valeur is None else float(valeur)


def _entier(valeur: Any) -> Optional[int]:
    return None if valeur is None else int(valeur)


class AdaptateurRest(AdaptateurStation):
    """Traduit le contrat REST d'une station vers le modèle commun."""

    def __init__(self, station: StationPartenaire,
                 identite: Optional[Identite] = None) -> None:
        super().__init__(station, identite)
        politique = station.politique
        self._client = httpx.Client(
            base_url=station.adresse_service,
            timeout=httpx.Timeout(connect=politique.delai_connexion_s,
                                  read=politique.delai_lecture_s,
                                  write=politique.delai_lecture_s,
                                  pool=politique.delai_total_s),
            headers={"Accept": "application/json",
                     "Accept-Charset": "utf-8"},
        )

    def __del__(self) -> None:  # pragma: no cover - libération opportuniste
        try:
            self._client.close()
        except Exception:
            pass

    def fermer(self) -> None:
        self._client.close()

    # ------------------------------------------------------------------ #
    # En-têtes d'authentification
    # ------------------------------------------------------------------ #
    def _entetes(self, correlation_id: Optional[str],
                 cle_idempotence: Optional[str] = None) -> dict[str, str]:
        entetes: dict[str, str] = {}
        if self.identite.type == JETON:
            entetes["Authorization"] = f"Bearer {self.identite.valeur}"
        else:
            entetes[self.station.authentification.champ_cle] = self.identite.valeur
        if correlation_id:
            entetes["X-Correlation-Id"] = correlation_id
        if cle_idempotence:
            entetes["Idempotency-Key"] = cle_idempotence
        return entetes

    # ------------------------------------------------------------------ #
    # Appel générique
    # ------------------------------------------------------------------ #
    def _appeler(self, operation: str, methode: str, chemin: str, *,
                 parametres: Optional[dict[str, Any]] = None,
                 corps: Optional[dict[str, Any]] = None,
                 correlation_id: Optional[str] = None,
                 workflow_id: Optional[str] = None,
                 cle_idempotence: Optional[str] = None,
                 reprisable: bool = True,
                 avec_statut: bool = False) -> Any:
        """Exécute une requête HTTP et retourne le JSON désérialisé."""
        nettoyes = ({cle: valeur for cle, valeur in parametres.items()
                     if valeur is not None} if parametres else None)

        def execution() -> Resultat:
            requete_brute = json.dumps(corps, ensure_ascii=False) if corps else None
            if nettoyes:
                details = ", ".join(f"{c}={v}" for c, v in nettoyes.items())
                requete_brute = (f"{methode} {chemin}?{details}"
                                 + (f"\n{requete_brute}" if requete_brute else ""))
            else:
                requete_brute = (f"{methode} {chemin}"
                                 + (f"\n{requete_brute}" if requete_brute else ""))
            try:
                reponse = self._client.request(
                    methode, chemin, params=nettoyes, json=corps,
                    headers=self._entetes(correlation_id, cle_idempotence))
            except httpx.ConnectError as erreur:
                raise ErreurStation(
                    self.station.id, operation, "INJOIGNABLE",
                    f"Service REST injoignable à l'adresse "
                    f"{self.station.adresse_service} : la station est-elle "
                    f"démarrée ?",
                    details={"requete_brute": requete_brute},
                    correlation_id=correlation_id) from erreur
            except (httpx.ReadTimeout, httpx.WriteTimeout,
                    httpx.PoolTimeout) as erreur:
                raise ErreurStation(
                    self.station.id, operation, "DELAI_DEPASSE",
                    f"La station n'a pas répondu dans le délai de "
                    f"{self.station.politique.delai_lecture_s} s.",
                    details={"requete_brute": requete_brute},
                    correlation_id=correlation_id) from erreur
            except httpx.ConnectTimeout as erreur:
                raise ErreurStation(
                    self.station.id, operation, "DELAI_DEPASSE",
                    "Délai de connexion dépassé.",
                    details={"requete_brute": requete_brute},
                    correlation_id=correlation_id) from erreur
            except httpx.HTTPError as erreur:
                raise ErreurStation(
                    self.station.id, operation, "ERREUR_SERVEUR",
                    f"Échec du transport HTTP : {erreur}",
                    details={"requete_brute": requete_brute},
                    correlation_id=correlation_id) from erreur

            texte = reponse.text
            if reponse.status_code >= 400:
                code, message, details = self._detail_erreur(reponse)
                cause = ("FAUTE_METIER" if reponse.status_code < 500
                         else "ERREUR_SERVEUR")
                raise ErreurStation(
                    self.station.id, operation, cause, message,
                    code_station=code, statut_http=reponse.status_code,
                    details={**details, "requete_brute": requete_brute,
                             "reponse_brute": texte},
                    correlation_id=correlation_id)

            if reponse.status_code == 204 or not texte:
                valeur: Any = None
            else:
                try:
                    valeur = reponse.json()
                except ValueError as erreur:
                    raise ErreurStation(
                        self.station.id, operation, "REPONSE_INVALIDE",
                        "Réponse non conforme au contrat : JSON illisible.",
                        statut_http=reponse.status_code,
                        details={"requete_brute": requete_brute,
                                 "reponse_brute": texte[:2000]},
                        correlation_id=correlation_id) from erreur

            if avec_statut:
                valeur = (valeur, reponse.status_code)
            return Resultat(valeur=valeur, requete_brute=requete_brute,
                            reponse_brute=texte, statut_http=reponse.status_code)

        return self.executer(operation, execution, correlation_id=correlation_id,
                             workflow_id=workflow_id, reprisable=reprisable,
                             adresse=f"{self.station.adresse_service}{chemin}")

    @staticmethod
    def _detail_erreur(reponse: httpx.Response
                       ) -> tuple[Optional[str], str, dict[str, Any]]:
        """Extrait le code métier du corps d'erreur de la station."""
        try:
            charge = reponse.json()
        except ValueError:
            return None, (f"Réponse HTTP {reponse.status_code} sans corps "
                          f"exploitable."), {}
        erreur = charge.get("erreur") if isinstance(charge, dict) else None
        if isinstance(erreur, dict):
            return (erreur.get("code"),
                    str(erreur.get("message") or f"Erreur {reponse.status_code}."),
                    {"details_station": erreur.get("details")})
        if isinstance(charge, dict) and "detail" in charge:
            return None, str(charge["detail"]), {}
        return None, f"Erreur HTTP {reponse.status_code}.", {}

    # ------------------------------------------------------------------ #
    # Traductions contrat REST -> modèle commun
    # ------------------------------------------------------------------ #
    def _disponibilite(self, source: dict[str, Any]) -> Disponibilite:
        return Disponibilite(
            louage_id=self.identifiant_global(source["louage_id"]),
            places_capacite=int(source["places_capacite"]),
            places_libres=int(source["places_libres"]),
            places_bloquees=int(source["places_bloquees"]),
            places_reservees=int(source["places_reservees"]),
            places_occupees=int(source["places_occupees"]),
            quota_en_ligne_restant=int(source["quota_en_ligne_restant"]),
            reservable=bool(source["reservable"]),
            etat=str(source["etat"]),
        )

    def _louage(self, source: dict[str, Any]) -> Louage:
        return Louage(
            id=self.identifiant_global(source["id"]),
            station_id=str(source["station_id"]),
            vehicule_id=int(source["vehicule_id"]),
            immatriculation=str(source["immatriculation"]),
            modele=str(source["modele"]),
            chauffeur_nom=source.get("chauffeur_nom"),
            destination=str(source["destination"]),
            ville_depart=str(source["ville_depart"]),
            etat=str(source["etat"]),
            position_file=int(source["position_file"]),
            tarif_dt=float(source["tarif_dt"]),
            duree_minutes=int(source["duree_minutes"]),
            disponibilite=self._disponibilite(source["disponibilite"]),
            cree_le=str(source["cree_le"]),
            remplissage_debut_le=source.get("remplissage_debut_le"),
            depart_le=source.get("depart_le"),
            arrivee_le=source.get("arrivee_le"),
        )

    def _reservation(self, source: dict[str, Any]) -> Reservation:
        return Reservation(
            code=str(source["code"]),
            station_id=str(source["station_id"]),
            louage_id=self.identifiant_global(source["louage_id"]),
            destination=str(source["destination"]),
            ville_depart=str(source["ville_depart"]),
            nom_passager=str(source["nom_passager"]),
            nb_places=int(source["nb_places"]),
            etat=str(source["etat"]),
            source=str(source["source"]),
            tarif_total_dt=float(source["tarif_total_dt"]),
            cree_le=str(source["cree_le"]),
            expire_le=source.get("expire_le"),
            confirme_le=source.get("confirme_le"),
            checkin_le=source.get("checkin_le"),
            cloture_le=source.get("cloture_le"),
            motif=source.get("motif"),
            correlation_id=source.get("correlation_id"),
        )

    # ------------------------------------------------------------------ #
    # Consultation
    # ------------------------------------------------------------------ #
    def sante(self, correlation_id: Optional[str] = None) -> SanteStation:
        charge = self._appeler("GetSante", "GET", "/sante",
                               correlation_id=correlation_id)
        version = str(charge["version_contrat"])
        return SanteStation(
            station_id=str(charge["station_id"]),
            station_nom=str(charge["station_nom"]),
            ville=str(charge["ville"]),
            protocole=str(charge.get("protocole", "REST")),
            statut=str(charge["statut"]),
            version_contrat=version,
            joignable=True,
            louages_actifs=_entier(charge.get("louages_actifs")),
            evenements_en_attente=_entier(charge.get("evenements_en_attente")),
            base_de_donnees=charge.get("base_de_donnees"),
            horloge=charge.get("horloge"),
            contrat_compatible=(version == self.station.version_contrat_attendue),
        )

    def trajets(self, correlation_id: Optional[str] = None) -> list[Trajet]:
        charge = self._appeler("GetTrajets", "GET", "/trajets",
                               correlation_id=correlation_id)
        return [Trajet(
            id=self.identifiant_global(t["id"]),
            station_id=str(t["station_id"]),
            ville_depart=str(t["ville_depart"]),
            ville_arrivee=str(t["ville_arrivee"]),
            distance_km=float(t["distance_km"]),
            duree_minutes=int(t["duree_minutes"]),
            tarif_dt=float(t["tarif_dt"]),
            louages_en_file=int(t["louages_en_file"]),
            places_disponibles_immediates=int(t["places_disponibles_immediates"]),
        ) for t in charge]

    def louages(self, destination: Optional[str] = None,
                actifs_seulement: bool = True,
                correlation_id: Optional[str] = None) -> list[Louage]:
        charge = self._appeler("GetLouages", "GET", "/louages",
                               parametres={"destination": destination,
                                           "actifs_seulement": actifs_seulement},
                               correlation_id=correlation_id)
        return [self._louage(l) for l in charge]

    def disponibilite(self, louage_id: str,
                      correlation_id: Optional[str] = None) -> Disponibilite:
        local = self.identifiant_local(louage_id)
        charge = self._appeler("GetDisponibilite", "GET",
                               f"/louages/{local}/disponibilite",
                               correlation_id=correlation_id)
        return self._disponibilite(charge)

    def tarifs(self, destination: Optional[str] = None,
               correlation_id: Optional[str] = None) -> list[Tarif]:
        charge = self._appeler("GetTarif", "GET", "/tarifs",
                               parametres={"destination": destination},
                               correlation_id=correlation_id)
        return [Tarif(station_id=str(t["station_id"]),
                      ville_depart=str(t["ville_depart"]),
                      ville_arrivee=str(t["ville_arrivee"]),
                      tarif_dt=float(t["tarif_dt"]),
                      distance_km=float(t["distance_km"]),
                      duree_minutes=int(t["duree_minutes"]),
                      devise=str(t.get("devise", "TND")))
                for t in charge]

    def files_attente(self, destination: Optional[str] = None,
                      correlation_id: Optional[str] = None) -> list[FileAttente]:
        charge = self._appeler("GetOrdreDepart", "GET", "/departs",
                               parametres={"destination": destination},
                               correlation_id=correlation_id)
        return [FileAttente(
            station_id=self.station.id,
            destination=str(o["destination"]),
            ville_depart=str(o["ville_depart"]),
            tarif_dt=float(o["tarif_dt"]),
            duree_minutes=int(o["duree_minutes"]),
            file=[EntreeFile(
                rang=int(e["rang"]),
                louage_id=self.identifiant_global(e["louage_id"]),
                immatriculation=str(e["immatriculation"]),
                etat=str(e["etat"]),
                places_libres=int(e["places_libres"]),
                places_occupees=int(e["places_occupees"]),
                capacite=int(e["capacite"]),
            ) for e in o.get("file", [])],
        ) for o in charge]

    def estimation(self, louage_id: str,
                   correlation_id: Optional[str] = None) -> EstimationAttente:
        local = self.identifiant_local(louage_id)
        charge = self._appeler("GetEstimationAttente", "GET",
                               f"/louages/{local}/estimation",
                               correlation_id=correlation_id)
        return EstimationAttente(
            louage_id=self.identifiant_global(charge["louage_id"]),
            destination=str(charge["destination"]),
            places_manquantes=int(charge["places_manquantes"]),
            qualite=str(charge["qualite"]),
            methode=str(charge["methode"]),
            observations=int(charge["observations"]),
            explication=str(charge["explication"]),
            taux_arrivee_par_heure=_reel(charge.get("taux_arrivee_par_heure")),
            minutes_estimees=_reel(charge.get("minutes_estimees")),
            minutes_min=_reel(charge.get("minutes_min")),
            minutes_max=_reel(charge.get("minutes_max")),
        )

    def historique_departs(self, destination: Optional[str] = None,
                           limite: int = 50,
                           correlation_id: Optional[str] = None
                           ) -> list[HistoriqueDepart]:
        charge = self._appeler("GetHistoriqueDeparts", "GET", "/historique",
                               parametres={"destination": destination,
                                           "limite": limite},
                               correlation_id=correlation_id)
        return [HistoriqueDepart(
            id=int(d["id"]),
            station_id=self.station.id,
            destination=str(d["destination"]),
            depart_le=str(d["depart_le"]),
            nb_passagers=int(d["nb_passagers"]),
            capacite=int(d["capacite"]),
            taux_occupation=float(d["taux_occupation"]),
            jour_semaine=int(d["jour_semaine"]),
            creneau_heure=int(d["creneau_heure"]),
            origine=str(d["origine"]),
            immatriculation=d.get("immatriculation"),
            arrivee_le=d.get("arrivee_le"),
            duree_remplissage_minutes=_reel(d.get("duree_remplissage_minutes")),
        ) for d in charge]

    # ------------------------------------------------------------------ #
    # Réservations
    # ------------------------------------------------------------------ #
    def reserver(self, louage_id: str, nom_passager: str, nb_places: int = 1,
                 telephone: Optional[str] = None,
                 source: str = "EN_LIGNE",
                 correlation_id: Optional[str] = None,
                 cle_idempotence: Optional[str] = None,
                 workflow_id: Optional[str] = None) -> ResultatReservation:
        corps: dict[str, Any] = {
            "louage_id": self.identifiant_global(louage_id),
            "nom_passager": nom_passager,
            "nb_places": nb_places,
            "source": source,
        }
        if telephone:
            corps["telephone"] = telephone
        if correlation_id:
            corps["correlation_id"] = correlation_id
        charge, statut = self._appeler(
            "ReserverPlace", "POST", "/reservations", corps=corps,
            correlation_id=correlation_id, workflow_id=workflow_id,
            cle_idempotence=cle_idempotence,
            # Sans clé d'idempotence, une reprise pourrait bloquer deux fois
            # des places : l'appel n'est alors tenté qu'une seule fois.
            reprisable=bool(cle_idempotence), avec_statut=True)
        # La station distingue 201 (créée) de 200 (clé d'idempotence rejouée).
        return ResultatReservation(reservation=self._reservation(charge),
                                   deja_existante=(statut == 200))

    def reservation(self, code: str,
                    correlation_id: Optional[str] = None) -> Reservation:
        charge = self._appeler("GetReservation", "GET", f"/reservations/{code}",
                               correlation_id=correlation_id)
        return self._reservation(charge)

    def confirmer(self, code: str, correlation_id: Optional[str] = None,
                  workflow_id: Optional[str] = None) -> Reservation:
        charge = self._appeler("ConfirmerReservation", "PATCH",
                               f"/reservations/{code}",
                               corps={"action": "confirmer"},
                               correlation_id=correlation_id,
                               workflow_id=workflow_id)
        return self._reservation(charge)

    def annuler(self, code: str, motif: Optional[str] = None,
                correlation_id: Optional[str] = None,
                workflow_id: Optional[str] = None) -> Reservation:
        charge = self._appeler("AnnulerReservation", "DELETE",
                               f"/reservations/{code}",
                               parametres={"motif": motif},
                               correlation_id=correlation_id,
                               workflow_id=workflow_id)
        return self._reservation(charge)

    def check_in(self, code: str, correlation_id: Optional[str] = None,
                 workflow_id: Optional[str] = None) -> Reservation:
        charge = self._appeler("CheckInPassager", "POST",
                               f"/reservations/{code}/check-in",
                               correlation_id=correlation_id,
                               workflow_id=workflow_id)
        return self._reservation(charge)

    # ------------------------------------------------------------------ #
    # Exploitation
    # ------------------------------------------------------------------ #
    def enregistrer_passager(self, louage_id: str, nom: str, nb_places: int = 1,
                             correlation_id: Optional[str] = None) -> dict[str, Any]:
        local = self.identifiant_local(louage_id)
        charge = self._appeler("EnregistrerPassager", "POST",
                               f"/louages/{local}/passagers",
                               corps={"nom": nom, "nb_places": nb_places},
                               correlation_id=correlation_id, reprisable=False)
        return {
            "id": int(charge["id"]),
            "louage_id": self.identifiant_global(charge["louage_id"]),
            "nom": str(charge["nom"]),
            "nb_places": int(charge["nb_places"]),
            "origine": str(charge["origine"]),
            "enregistre_le": charge.get("enregistre_le"),
        }

    def confirmer_depart(self, louage_id: str, force: bool = False,
                         motif: Optional[str] = None,
                         correlation_id: Optional[str] = None) -> dict[str, Any]:
        local = self.identifiant_local(louage_id)
        charge = self._appeler("ConfirmerDepart", "POST",
                               f"/louages/{local}/depart",
                               corps={"force": force, "motif": motif},
                               correlation_id=correlation_id, reprisable=False)
        louage = charge.get("louage")
        return {
            "louage": self._louage(louage).dict() if louage else None,
            "louage_id": self.identifiant_global(
                charge.get("louage_id") or (louage or {}).get("id") or local),
            "etat": charge.get("etat") or (louage or {}).get("etat"),
            "depart_le": charge.get("depart_le") or (louage or {}).get("depart_le"),
            "nb_passagers": _entier(charge.get("nb_passagers")),
            "reservations_liberees": list(charge.get("reservations_liberees") or []),
            "louage_suivant": (self.identifiant_global(charge["louage_suivant"])
                               if charge.get("louage_suivant") else None),
            "duree_remplissage_minutes": _reel(
                charge.get("duree_remplissage_minutes")),
        }

    def confirmer_arrivee(self, louage_id: str,
                          correlation_id: Optional[str] = None) -> dict[str, Any]:
        local = self.identifiant_local(louage_id)
        charge = self._appeler("ConfirmerArrivee", "POST",
                               f"/louages/{local}/arrivee", corps={},
                               correlation_id=correlation_id, reprisable=False)
        louage = self._louage(charge)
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
            try:
                return adaptateur.regler_horloge(reference_simulee, vitesse,
                                                 correlation_id)
            finally:
                adaptateur.fermer()  # type: ignore[attr-defined]
        charge = self._appeler("ReglerHorloge", "PUT", "/admin/horloge",
                               corps={"reference_simulee": reference_simulee,
                                      "vitesse": vitesse},
                               correlation_id=correlation_id, reprisable=False)
        return charge

    def balayer_expirations(self,
                            correlation_id: Optional[str] = None) -> list[str]:
        if self.identite.type != CLE_ADMIN:
            adaptateur = self.avec_identite(Identite(
                CLE_ADMIN, self.station.authentification_admin().cle()))
            try:
                return adaptateur.balayer_expirations(correlation_id)
            finally:
                adaptateur.fermer()  # type: ignore[attr-defined]
        charge = self._appeler("BalayerExpirations", "POST", "/admin/expirations",
                               correlation_id=correlation_id, reprisable=False)
        return [str(code) for code in (charge.get("expirees") or [])]

    # ------------------------------------------------------------------ #
    # Contrat
    # ------------------------------------------------------------------ #
    def telecharger_contrat(self) -> tuple[str, str]:
        adresse = self.station.adresse_contrat
        try:
            reponse = httpx.get(
                adresse, timeout=self.station.politique.delai_lecture_s)
            reponse.raise_for_status()
        except httpx.HTTPError as erreur:
            raise ErreurStation(
                self.station.id, "TelechargerOpenAPI", "INJOIGNABLE",
                f"Document OpenAPI inaccessible à l'adresse {adresse} : "
                f"{erreur}") from erreur
        return (reponse.headers.get("Content-Type", "application/json"),
                reponse.text)
