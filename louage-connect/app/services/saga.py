# -*- coding: utf-8 -*-
"""Orchestrateur de réservations : Saga à transactions compensatoires.

Réserver un voyage composé revient à obtenir une place auprès de deux
stations autonomes qui ne partagent rien. L'orchestration se fait en deux
temps, exactement comme au guichet :

1. **blocage** — une place temporaire est demandée sur chaque segment, dans
   l'ordre du voyage ;
2. **confirmation** — une fois tous les segments bloqués, chaque place est
   confirmée.

Si une étape échoue, les étapes déjà réussies sont **compensées** en ordre
inverse (annulation des places obtenues). Le voyageur n'est jamais laissé avec
la moitié d'un voyage.

Propriétés mises en œuvre :

* **idempotence** — chaque étape porte une clé stable
  ``<workflow>:<rang>:<action>`` transmise à la station, de sorte qu'une
  reprise réseau ne bloque jamais deux places ;
* **corrélation** — un identifiant unique traverse tous les appels et apparaît
  dans le journal technique des deux protocoles ;
* **persistance** — chaque transition est écrite avant l'appel suivant ;
* **reprise** — au démarrage, les workflows en suspens sont réexaminés en
  interrogeant les stations, puis achevés ou compensés ;
* **délais bornés** — un workflow dépasse son échéance plutôt que de rester
  indéfiniment en cours ;
* **compensation différée** — si une annulation échoue techniquement, elle est
  réessayée au lieu d'être oubliée.
"""
from __future__ import annotations

import logging
import time
import uuid
from typing import Any, Optional

from app.adaptateurs import fabrique
from app.core import clock
from app.core.config import REGLES
from app.core.errors import (
    ErreurStation,
    OrchestrationEchouee,
    RequeteInvalide,
    RessourceIntrouvable,
)
from app.modele import workflow as modele
from app.modele.commun import Reservation
from app.repositories import workflows as depot
from app.services import demande

LOGGER = logging.getLogger("louageconnect.saga")

#: Préfixe des identifiants de workflow.
PREFIXE = "wf"


def nouvel_identifiant() -> str:
    return f"{PREFIXE}-{uuid.uuid4().hex[:12]}"


def nouvelle_correlation() -> str:
    return f"lc-{uuid.uuid4().hex[:16]}"


# --------------------------------------------------------------------------- #
# Préparation
# --------------------------------------------------------------------------- #
def _etapes_depuis_itineraire(workflow_id: str, itineraire: dict[str, Any]
                              ) -> list[modele.Etape]:
    """Construit le plan d'exécution : un blocage puis une confirmation par segment.

    Les blocages portent les rangs 1..n, les confirmations les rangs
    n+1..2n : l'ordre des rangs est l'ordre d'exécution, et l'ordre inverse
    celui de la compensation.
    """
    segments = itineraire["segments"]
    etapes: list[modele.Etape] = []
    for index, segment in enumerate(segments, start=1):
        etapes.append(modele.Etape(
            rang=index,
            station_id=segment["station_id"],
            protocole=segment["protocole"],
            operation="ReserverPlace",
            action=modele.RESERVER,
            cle_idempotence=f"{workflow_id}:{index}:{modele.RESERVER}",
            requete={
                "louage_id": segment["louage_id"],
                "segment": index,
                "ville_depart": segment["ville_depart"],
                "ville_arrivee": segment["ville_arrivee"],
                "tarif_dt": segment["tarif_dt"],
            },
        ))
    decalage = len(segments)
    for index, segment in enumerate(segments, start=1):
        etapes.append(modele.Etape(
            rang=decalage + index,
            station_id=segment["station_id"],
            protocole=segment["protocole"],
            operation="ConfirmerReservation",
            action=modele.CONFIRMER,
            cle_idempotence=f"{workflow_id}:{index}:{modele.CONFIRMER}",
            requete={"segment": index},
        ))
    return etapes


def _verifier_itineraire(itineraire: dict[str, Any], nb_places: int) -> None:
    """Refuse d'orchestrer ce qui n'est pas réservable, avant tout appel."""
    segments = itineraire.get("segments") or []
    if not segments:
        raise RequeteInvalide("L'itinéraire ne comporte aucun segment.")
    if len(segments) > REGLES.correspondances_max + 1:
        raise RequeteInvalide(
            f"L'itinéraire comporte {len(segments)} segments alors que la "
            f"plateforme en compose {REGLES.correspondances_max + 1} au "
            f"maximum.")
    for index, segment in enumerate(segments, start=1):
        if not segment.get("louage_id"):
            raise OrchestrationEchouee(
                f"Le segment {index} ({segment.get('ville_depart')} → "
                f"{segment.get('ville_arrivee')}) n'a aucun louage réservable : "
                f"la réservation ne peut pas être engagée.",
                {"segment": index, "garantie": segment.get("garantie")})
        if int(segment.get("places_reservables") or 0) < nb_places:
            raise OrchestrationEchouee(
                f"Le segment {index} ({segment.get('ville_depart')} → "
                f"{segment.get('ville_arrivee')}) n'offre que "
                f"{segment.get('places_reservables')} place(s) réservable(s) "
                f"en ligne pour {nb_places} demandée(s).",
                {"segment": index,
                 "places_reservables": segment.get("places_reservables")})


# --------------------------------------------------------------------------- #
# Exécution d'une étape
# --------------------------------------------------------------------------- #
def _executer_reservation(wf: modele.Workflow, etape: modele.Etape
                          ) -> Reservation:
    adaptateur = fabrique.pour_station(etape.station_id)
    resultat = adaptateur.reserver(
        louage_id=etape.requete["louage_id"],
        nom_passager=wf.nom_passager,
        nb_places=wf.nb_places,
        telephone=wf.telephone,
        source="EN_LIGNE",
        correlation_id=wf.correlation_id,
        cle_idempotence=etape.cle_idempotence,
        workflow_id=wf.id,
    )
    etape.reponse = {
        "code": resultat.reservation.code,
        "etat": resultat.reservation.etat,
        "deja_existante": resultat.deja_existante,
        "expire_le": resultat.reservation.expire_le,
        "tarif_total_dt": resultat.reservation.tarif_total_dt,
    }
    etape.reference_station = resultat.reservation.code
    depot.suivre_reservation(
        code=resultat.reservation.code,
        station_id=etape.station_id,
        workflow_id=wf.id,
        louage_id=resultat.reservation.louage_id,
        segment=int(etape.requete.get("segment") or etape.rang),
        ville_depart=resultat.reservation.ville_depart,
        ville_arrivee=resultat.reservation.destination,
        nb_places=resultat.reservation.nb_places,
        etat=resultat.reservation.etat,
        tarif_total_dt=resultat.reservation.tarif_total_dt,
        expire_le=resultat.reservation.expire_le,
    )
    return resultat.reservation


def _executer_confirmation(wf: modele.Workflow, etape: modele.Etape
                           ) -> Reservation:
    code = _code_du_segment(wf, int(etape.requete.get("segment") or 1))
    if code is None:
        raise OrchestrationEchouee(
            f"Aucune place bloquée à confirmer pour le segment "
            f"{etape.requete.get('segment')}.")
    adaptateur = fabrique.pour_station(etape.station_id)
    reservation = adaptateur.confirmer(
        code, correlation_id=wf.correlation_id, workflow_id=wf.id)
    etape.reference_station = reservation.code
    etape.reponse = {"code": reservation.code, "etat": reservation.etat,
                     "confirme_le": reservation.confirme_le}
    depot.majorer_etat_reservation(reservation.code, reservation.etat)
    return reservation


def _code_du_segment(wf: modele.Workflow, segment: int) -> Optional[str]:
    """Code de réservation obtenu pour un segment donné."""
    for etape in wf.etapes:
        if (etape.action == modele.RESERVER
                and int(etape.requete.get("segment") or etape.rang) == segment
                and etape.reference_station):
            return etape.reference_station
    return None


def _executer_etape(wf: modele.Workflow, etape: modele.Etape) -> None:
    """Exécute une étape avançante, en persistant chaque transition."""
    etape.etat = modele.ETAPE_EN_COURS
    etape.tentatives += 1
    depot.enregistrer_etape(wf.id, etape)

    depart = time.perf_counter()
    try:
        if etape.action == modele.RESERVER:
            _executer_reservation(wf, etape)
        elif etape.action == modele.CONFIRMER:
            _executer_confirmation(wf, etape)
        else:
            raise RequeteInvalide(f"Action « {etape.action} » inconnue.")
    except ErreurStation as erreur:
        etape.duree_ms = (time.perf_counter() - depart) * 1000
        etape.etat = modele.ECHOUEE
        etape.erreur_cause = erreur.cause
        etape.erreur_message = erreur.message
        depot.enregistrer_etape(wf.id, etape)
        raise

    etape.duree_ms = (time.perf_counter() - depart) * 1000
    etape.etat = modele.REUSSIE
    etape.erreur_cause = None
    etape.erreur_message = None
    depot.enregistrer_etape(wf.id, etape)


# --------------------------------------------------------------------------- #
# Compensation
# --------------------------------------------------------------------------- #
def compenser(wf: modele.Workflow, motif: str) -> str:
    """Défait les effets déjà produits, en ordre inverse d'exécution.

    Une annulation refusée parce que la réservation est déjà annulée ou
    expirée est un succès de compensation : l'effet à défaire n'existe plus.
    Une annulation qui échoue techniquement laisse l'étape en
    ``COMPENSATION_IMPOSSIBLE``, pour être réessayée plus tard.
    """
    a_compenser = wf.etapes_a_compenser()
    if not a_compenser:
        return modele.NON_REQUISE

    # Une place n'est annulée qu'une fois, même si deux étapes la citent.
    deja_traitees: set[str] = set()
    echecs = 0
    compensees = 0

    for etape in a_compenser:
        code = etape.reference_station
        if code is None or code in deja_traitees:
            etape.etat = modele.COMPENSEE
            depot.enregistrer_etape(wf.id, etape)
            continue
        deja_traitees.add(code)
        adaptateur = fabrique.pour_station(etape.station_id)
        try:
            reservation = adaptateur.annuler(
                code, motif=motif, correlation_id=wf.correlation_id,
                workflow_id=wf.id)
            etape.etat = modele.COMPENSEE
            etape.reponse = {**etape.reponse, "compensation": {
                "etat": reservation.etat, "cloture_le": reservation.cloture_le}}
            depot.majorer_etat_reservation(code, reservation.etat)
            compensees += 1
        except ErreurStation as erreur:
            if erreur.cause == "FAUTE_METIER":
                # La station refuse : la place n'est plus à elle de rendre
                # (déjà annulée, expirée ou consommée). L'effet est défait.
                etape.etat = modele.COMPENSEE
                etape.reponse = {**etape.reponse, "compensation": {
                    "refus_station": erreur.code_station,
                    "message": erreur.message}}
                compensees += 1
                LOGGER.info(
                    "Compensation de %s déjà sans objet (%s) : %s",
                    code, erreur.code_station, erreur.message)
            else:
                etape.etat = modele.COMPENSATION_IMPOSSIBLE
                etape.erreur_cause = erreur.cause
                etape.erreur_message = erreur.message
                echecs += 1
                LOGGER.warning(
                    "Compensation de %s impossible pour l'instant (%s) : %s",
                    code, erreur.cause, erreur.message)
        depot.enregistrer_etape(wf.id, etape)

    if echecs == 0:
        return modele.REUSSIE_TOTALE
    if compensees == 0:
        return modele.IMPOSSIBLE
    return modele.PARTIELLE


def rejouer_compensations(limite: int = 20) -> dict[str, Any]:
    """Réessaie les compensations qui avaient échoué techniquement.

    Appelée périodiquement : une station momentanément injoignable ne doit pas
    laisser une place bloquée indéfiniment chez elle.
    """
    traites: list[dict[str, Any]] = []
    for wf in depot.lister(etat=modele.ECHEC_PARTIEL, limite=limite,
                           avec_etapes=True):
        a_reprendre = [e for e in wf.etapes
                       if e.etat == modele.COMPENSATION_IMPOSSIBLE]
        for etape in a_reprendre:
            # L'étape redevient compensable le temps du nouvel essai.
            etape.etat = modele.REUSSIE
        resultat = compenser(wf, "reprise de compensation différée")
        if resultat == modele.REUSSIE_TOTALE:
            depot.enregistrer_etat(
                wf, etat=modele.ECHEC_COMPENSE,
                compensation_etat=modele.REUSSIE_TOTALE, termine=True)
        else:
            depot.enregistrer_etat(wf, compensation_etat=resultat)
        traites.append({"workflow_id": wf.id, "etapes": len(a_reprendre),
                        "compensation": resultat})
    return {"workflows_traites": len(traites), "details": traites}


# --------------------------------------------------------------------------- #
# Réservation d'un itinéraire
# --------------------------------------------------------------------------- #
def reserver_itineraire(itineraire: dict[str, Any], nom_passager: str,
                        nb_places: int = 1, telephone: Optional[str] = None,
                        voyageur_id: Optional[int] = None,
                        cle_idempotence: Optional[str] = None,
                        correlation_id: Optional[str] = None,
                        confirmer: bool = True) -> modele.Workflow:
    """Orchestre la réservation complète d'un itinéraire.

    ``confirmer=False`` s'arrête après le blocage des places : utile pour
    laisser le voyageur confirmer lui-même, et pour éprouver la reprise.
    """
    if cle_idempotence:
        existant = depot.par_cle_idempotence(cle_idempotence)
        if existant is not None:
            LOGGER.info("Workflow %s rejoué par clé d'idempotence %s",
                        existant.id, cle_idempotence)
            return existant

    if nb_places < 1 or nb_places > REGLES.places_max_par_demande:
        raise RequeteInvalide(
            f"Nombre de places invalide : entre 1 et "
            f"{REGLES.places_max_par_demande}.")
    _verifier_itineraire(itineraire, nb_places)

    workflow_id = nouvel_identifiant()
    segments = itineraire["segments"]
    wf = modele.Workflow(
        id=workflow_id,
        correlation_id=correlation_id or nouvelle_correlation(),
        cle_idempotence=cle_idempotence,
        type=itineraire.get("type") or ("DIRECT" if len(segments) == 1
                                        else "COMPOSE"),
        etat=modele.CREE,
        voyageur_id=voyageur_id,
        nom_passager=nom_passager,
        telephone=telephone,
        nb_places=nb_places,
        ville_depart=itineraire["ville_depart"],
        ville_arrivee=itineraire["ville_arrivee"],
        itineraire=itineraire,
        echeance_le=clock.iso(clock.dans(REGLES.duree_vie_workflow_s)),
    )
    wf.etapes = _etapes_depuis_itineraire(workflow_id, itineraire)
    depot.creer(wf)
    LOGGER.info("Workflow %s créé (%s → %s, %s segment(s), corrélation %s)",
                wf.id, wf.ville_depart, wf.ville_arrivee, len(segments),
                wf.correlation_id)

    return _poursuivre(wf, confirmer=confirmer)


def _poursuivre(wf: modele.Workflow, confirmer: bool = True
                ) -> modele.Workflow:
    """Exécute les étapes restantes, puis conclut ou compense."""
    depot.enregistrer_etat(wf, etat=modele.EN_COURS)

    blocages = [e for e in sorted(wf.etapes, key=lambda e: e.rang)
                if e.action == modele.RESERVER]
    confirmations = [e for e in sorted(wf.etapes, key=lambda e: e.rang)
                     if e.action == modele.CONFIRMER]

    try:
        for etape in blocages:
            if etape.etat == modele.REUSSIE:
                continue
            _verifier_echeance(wf)
            _executer_etape(wf, etape)
    except ErreurStation as erreur:
        return _echouer(wf, erreur)
    except OrchestrationEchouee as erreur:
        return _echouer_plateforme(wf, erreur)

    depot.enregistrer_etat(wf, etat=modele.PLACES_BLOQUEES,
                           resultat=_resultat(wf))

    if not confirmer:
        return wf

    try:
        for etape in confirmations:
            if etape.etat == modele.REUSSIE:
                continue
            _verifier_echeance(wf)
            _executer_etape(wf, etape)
    except ErreurStation as erreur:
        return _echouer(wf, erreur)
    except OrchestrationEchouee as erreur:
        return _echouer_plateforme(wf, erreur)

    depot.enregistrer_etat(wf, etat=modele.CONFIRME,
                           compensation_etat=modele.NON_REQUISE,
                           resultat=_resultat(wf), termine=True)
    LOGGER.info("Workflow %s confirmé : %s", wf.id, ", ".join(wf.reservations()))
    _notifier(wf, "VOYAGE_CONFIRME",
              f"Voyage {wf.ville_depart} → {wf.ville_arrivee} confirmé.")
    return wf


def _verifier_echeance(wf: modele.Workflow) -> None:
    """Abandonne plutôt que de poursuivre une orchestration périmée."""
    if wf.echeance_le and clock.est_depasse(wf.echeance_le):
        raise OrchestrationEchouee(
            f"Délai de vie du workflow dépassé ({wf.echeance_le}) : "
            f"l'orchestration est abandonnée et les places rendues.",
            {"echeance_le": wf.echeance_le})


def _echouer(wf: modele.Workflow, erreur: ErreurStation) -> modele.Workflow:
    """Conclut un workflow sur l'échec d'une station, après compensation."""
    etat_compensation = compenser(
        wf, f"échec d'orchestration : {erreur.cause}")
    wf = _conclure_echec(wf, f"STATION_{erreur.cause}",
                         f"[{erreur.station_id}/{erreur.operation}] "
                         f"{erreur.message}", etat_compensation)
    demande.enregistrer_intention(
        wf.ville_depart, wf.ville_arrivee, wf.nb_places, "ECHEC_RESERVATION",
        details={"cause": erreur.cause, "station": erreur.station_id,
                 "operation": erreur.operation, "workflow_id": wf.id},
        correlation_id=wf.correlation_id)
    return wf


def _echouer_plateforme(wf: modele.Workflow, erreur: OrchestrationEchouee
                        ) -> modele.Workflow:
    etat_compensation = compenser(wf, f"échec d'orchestration : {erreur.code}")
    est_expire = "Délai de vie" in erreur.message
    wf = _conclure_echec(wf, erreur.code, erreur.message, etat_compensation,
                         etat_force=modele.EXPIRE if est_expire else None)
    return wf


def _conclure_echec(wf: modele.Workflow, code: str, message: str,
                    etat_compensation: str,
                    etat_force: Optional[str] = None) -> modele.Workflow:
    if etat_compensation in (modele.PARTIELLE, modele.IMPOSSIBLE):
        etat = modele.ECHEC_PARTIEL
        termine = False
    elif etat_compensation == modele.NON_REQUISE:
        etat = etat_force or modele.ECHEC
        termine = True
    else:
        etat = etat_force or modele.ECHEC_COMPENSE
        termine = True

    depot.enregistrer_etat(wf, etat=etat, echec_code=code,
                           echec_message=message,
                           compensation_etat=etat_compensation,
                           resultat=_resultat(wf), termine=termine)
    LOGGER.warning("Workflow %s en échec (%s) — compensation : %s",
                   wf.id, code, etat_compensation)
    _notifier(wf, "VOYAGE_ECHOUE",
              f"Réservation {wf.ville_depart} → {wf.ville_arrivee} "
              f"impossible : {message}")
    return wf


def _resultat(wf: modele.Workflow) -> dict[str, Any]:
    """Résumé persistable de ce que les stations ont réellement accordé."""
    reservations = []
    for etape in sorted(wf.etapes, key=lambda e: e.rang):
        if etape.action != modele.RESERVER or not etape.reference_station:
            continue
        suivie = depot.reservation_suivie(etape.reference_station) or {}
        reservations.append({
            "segment": int(etape.requete.get("segment") or etape.rang),
            "station_id": etape.station_id,
            "protocole": etape.protocole,
            "code": etape.reference_station,
            "louage_id": etape.requete.get("louage_id"),
            "ville_depart": etape.requete.get("ville_depart"),
            "ville_arrivee": etape.requete.get("ville_arrivee"),
            "etat_connu": suivie.get("etat_connu"),
            "expire_le": suivie.get("expire_le"),
            "tarif_total_dt": suivie.get("tarif_total_dt"),
        })
    return {
        "reservations": reservations,
        "tarif_total_dt": round(sum(r.get("tarif_total_dt") or 0.0
                                    for r in reservations), 3),
        "nb_segments": len(wf.itineraire.get("segments") or []),
        "coherence": ("Cohérence compensatoire : chaque place est détenue par "
                      "sa station ; en cas d'échec les places obtenues sont "
                      "rendues par annulation, sans transaction distribuée."),
    }


def _notifier(wf: modele.Workflow, type_notification: str, message: str) -> None:
    """Prévient le voyageur, sans jamais faire échouer l'orchestration."""
    try:
        from app.services import notifications
        notifications.publier(
            destinataire=str(wf.voyageur_id or "*"),
            type_notification=type_notification,
            titre=f"{wf.ville_depart} → {wf.ville_arrivee}",
            message=message,
            payload={"workflow_id": wf.id, "etat": wf.etat,
                     "reservations": wf.reservations()},
            correlation_id=wf.correlation_id)
    except Exception as erreur:  # pragma: no cover - la notification est annexe
        LOGGER.debug("Notification non publiée : %s", erreur)


# --------------------------------------------------------------------------- #
# Actions du voyageur
# --------------------------------------------------------------------------- #
def confirmer_workflow(workflow_id: str) -> modele.Workflow:
    """Confirme les places bloquées d'un workflow laissé en attente."""
    wf = depot.charger(workflow_id)
    if wf.etat == modele.CONFIRME:
        return wf
    if wf.etat != modele.PLACES_BLOQUEES:
        raise OrchestrationEchouee(
            f"Le workflow {workflow_id} est dans l'état {wf.etat} : "
            f"il n'y a pas de place bloquée à confirmer.",
            {"etat": wf.etat})
    return _poursuivre(wf, confirmer=True)


def annuler_workflow(workflow_id: str,
                     motif: str = "annulation demandée par le voyageur"
                     ) -> modele.Workflow:
    """Annule un voyage : les places obtenues sont rendues aux stations."""
    wf = depot.charger(workflow_id)
    if wf.etat in (modele.ANNULE, modele.ECHEC_COMPENSE, modele.ECHEC):
        return wf
    etat_compensation = compenser(wf, motif)
    if etat_compensation in (modele.PARTIELLE, modele.IMPOSSIBLE):
        depot.enregistrer_etat(wf, etat=modele.ECHEC_PARTIEL,
                               echec_code="ANNULATION_PARTIELLE",
                               echec_message=motif,
                               compensation_etat=etat_compensation)
    else:
        depot.enregistrer_etat(wf, etat=modele.ANNULE,
                               compensation_etat=etat_compensation,
                               resultat=_resultat(wf), termine=True)
        _notifier(wf, "VOYAGE_ANNULE",
                  f"Voyage {wf.ville_depart} → {wf.ville_arrivee} annulé ; "
                  f"les places ont été rendues aux stations.")
    return wf


def etat_workflow(workflow_id: str, rafraichir: bool = False
                  ) -> dict[str, Any]:
    """État d'un workflow ; ``rafraichir`` réinterroge les stations.

    L'état des places affiché provient toujours des stations : la plateforme
    ne se contente pas de ce qu'elle a mémorisé lorsqu'on lui demande la
    vérité.
    """
    wf = depot.charger(workflow_id)
    donnees = wf.dict()
    if not rafraichir:
        donnees["places"] = depot.reservations_suivies(workflow_id)
        return donnees

    places = []
    for suivie in depot.reservations_suivies(workflow_id):
        adaptateur = fabrique.pour_station(suivie["station_id"])
        try:
            reservation = adaptateur.reservation(
                suivie["code"], correlation_id=wf.correlation_id)
            depot.majorer_etat_reservation(reservation.code, reservation.etat,
                                           reservation.expire_le)
            places.append({**suivie, "etat_connu": reservation.etat,
                           "etat_station": reservation.etat,
                           "expire_le": reservation.expire_le,
                           "verifie": True})
        except ErreurStation as erreur:
            places.append({**suivie, "verifie": False,
                           "erreur": f"{erreur.cause} : {erreur.message}"})
    donnees["places"] = places
    return donnees


# --------------------------------------------------------------------------- #
# Reprise après redémarrage
# --------------------------------------------------------------------------- #
def reprendre() -> dict[str, Any]:
    """Reprend les workflows laissés en suspens par un arrêt de la plateforme.

    Pour chaque workflow non terminé, l'état réel est demandé aux stations :

    * une place encore tenue et un workflow périmé  → compensation ;
    * un workflow dont les places sont bloquées et l'échéance non atteinte →
      poursuite de la confirmation ;
    * une compensation restée impossible → nouvel essai.

    C'est ce qui garantit qu'un redémarrage ne laisse aucune place bloquée
    sans propriétaire.
    """
    rapport: list[dict[str, Any]] = []
    for wf in depot.a_reprendre():
        action = "AUCUNE"
        try:
            etats = _etats_reels(wf)
            perime = bool(wf.echeance_le and clock.est_depasse(wf.echeance_le))

            if wf.etat == modele.ECHEC_PARTIEL:
                resultat = rejouer_compensations(limite=1)
                action = f"COMPENSATION_REESSAYEE:{resultat['workflows_traites']}"
            elif perime:
                etat_compensation = compenser(
                    wf, "reprise après redémarrage : workflow périmé")
                _conclure_echec(wf, "WORKFLOW_EXPIRE",
                                "Workflow repris après redémarrage alors que "
                                "son délai de vie était dépassé.",
                                etat_compensation, etat_force=modele.EXPIRE)
                action = f"EXPIRE_COMPENSE:{etat_compensation}"
            elif all(etat in ("CONFIRMEE", "CHECK_IN_EFFECTUE", "UTILISEE")
                     for etat in etats.values()) and etats:
                depot.enregistrer_etat(
                    wf, etat=modele.CONFIRME,
                    compensation_etat=modele.NON_REQUISE,
                    resultat=_resultat(wf), termine=True)
                action = "DEJA_CONFIRME"
            elif any(etat in ("EXPIREE", "ANNULEE") for etat in etats.values()):
                # Une place a été perdue pendant l'arrêt : le voyage composé
                # n'a plus de sens, les autres places sont rendues.
                etat_compensation = compenser(
                    wf, "reprise : une place du voyage a expiré")
                _conclure_echec(wf, "PLACE_PERDUE",
                                "Une place du voyage a expiré ou été annulée "
                                "pendant l'arrêt de la plateforme.",
                                etat_compensation)
                action = f"PLACE_PERDUE:{etat_compensation}"
            else:
                _poursuivre(wf, confirmer=True)
                action = f"POURSUIVI:{wf.etat}"
        except ErreurStation as erreur:
            action = f"STATION_INJOIGNABLE:{erreur.cause}"
            LOGGER.warning("Reprise du workflow %s différée : %s",
                           wf.id, erreur.message)
        rapport.append({"workflow_id": wf.id, "etat_initial": wf.etat,
                        "action": action, "etat_final": wf.etat})
    if rapport:
        LOGGER.info("Reprise de %d workflow(s) en suspens", len(rapport))
    return {"workflows_repris": len(rapport), "details": rapport}


def _etats_reels(wf: modele.Workflow) -> dict[str, str]:
    """Interroge les stations sur l'état réel des places du workflow."""
    etats: dict[str, str] = {}
    for suivie in depot.reservations_suivies(wf.id):
        adaptateur = fabrique.pour_station(suivie["station_id"])
        try:
            reservation = adaptateur.reservation(
                suivie["code"], correlation_id=wf.correlation_id)
            etats[suivie["code"]] = reservation.etat
            depot.majorer_etat_reservation(reservation.code, reservation.etat,
                                           reservation.expire_le)
        except ErreurStation as erreur:
            if erreur.cause == "FAUTE_METIER":
                # La station ne connaît pas ce code : la place n'existe plus.
                etats[suivie["code"]] = "INTROUVABLE"
            else:
                raise
    return etats


def balayer_echeances(limite: int = 50) -> dict[str, Any]:
    """Abandonne et compense les workflows dont l'échéance est dépassée."""
    traites = []
    for etat in (modele.CREE, modele.EN_COURS, modele.PLACES_BLOQUEES):
        for wf in depot.lister(etat=etat, limite=limite, avec_etapes=True):
            if not wf.echeance_le or not clock.est_depasse(wf.echeance_le):
                continue
            etat_compensation = compenser(wf, "échéance du workflow dépassée")
            _conclure_echec(wf, "WORKFLOW_EXPIRE",
                            f"Délai de vie dépassé ({wf.echeance_le}) : les "
                            f"places obtenues ont été rendues.",
                            etat_compensation, etat_force=modele.EXPIRE)
            traites.append({"workflow_id": wf.id,
                            "compensation": etat_compensation})
    return {"workflows_expires": len(traites), "details": traites}


def statistiques() -> dict[str, Any]:
    return depot.statistiques()
