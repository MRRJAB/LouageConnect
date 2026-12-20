# -*- coding: utf-8 -*-
"""Espace voyageur : comptes, recherche, réservation, suivi.

Ce routeur est le service que consomme l'interface du voyageur. Chaque
opération déclenche de véritables appels aux services Web des stations ; rien
n'est servi depuis un cache de données métier.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, Query, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from app.api import schemas
from app.api.deps import Appelant, appelant_optionnel, voyageur_requis
from app.core.errors import NonAutorise, RessourceIntrouvable
from app.core.security import creer_jeton
from app.modele import workflow as modele_workflow
from app.repositories import voyageurs as depot_voyageurs
from app.repositories import workflows as depot_workflows
from app.services import consultation, demande, notifications, recherche, saga, voyages

routeur = APIRouter(tags=["Espace voyageur"])


# --------------------------------------------------------------------------- #
# Comptes
# --------------------------------------------------------------------------- #
@routeur.post("/inscription", response_model=schemas.Jeton,
              status_code=status.HTTP_201_CREATED,
              summary="Créer un compte voyageur")
def inscription(corps: schemas.Inscription) -> dict[str, Any]:
    voyageur = depot_voyageurs.creer(
        identifiant=corps.identifiant, nom_complet=corps.nom_complet,
        mot_de_passe=corps.mot_de_passe, telephone=corps.telephone)
    jeton, duree = creer_jeton(voyageur["identifiant"], voyageur["role"],
                               voyageur["nom_complet"], voyageur["id"])
    return {"access_token": jeton, "expire_dans": duree,
            "role": voyageur["role"], "nom_complet": voyageur["nom_complet"],
            "voyageur_id": voyageur["id"]}


@routeur.post("/connexion", response_model=schemas.Jeton,
              summary="Se connecter et obtenir un jeton")
def connexion(corps: schemas.Connexion) -> dict[str, Any]:
    voyageur = depot_voyageurs.authentifier(corps.identifiant,
                                            corps.mot_de_passe)
    if voyageur is None:
        raise NonAutorise("Identifiant ou mot de passe incorrect.")
    jeton, duree = creer_jeton(voyageur["identifiant"], voyageur["role"],
                               voyageur["nom_complet"], voyageur["id"])
    return {"access_token": jeton, "expire_dans": duree,
            "role": voyageur["role"], "nom_complet": voyageur["nom_complet"],
            "voyageur_id": voyageur["id"]}


@routeur.get("/moi", summary="Identité de l'appelant")
def moi(appelant: Appelant = Depends(voyageur_requis)) -> dict[str, Any]:
    return {"identite": appelant.identite, "role": appelant.role,
            "via": appelant.via, "voyageur_id": appelant.voyageur_id,
            "nom_complet": appelant.nom_complet}


# --------------------------------------------------------------------------- #
# Réseau et offres
# --------------------------------------------------------------------------- #
@routeur.get("/reseau", summary="Villes et liaisons publiées par les stations")
def reseau(rafraichir: bool = Query(default=False),
           x_correlation_id: Optional[str] = Header(default=None)
           ) -> dict[str, Any]:
    return consultation.reseau(correlation_id=x_correlation_id,
                               rafraichir=rafraichir)


@routeur.get("/destinations", summary="Destinations joignables depuis une ville")
def destinations(ville: str = Query(min_length=2),
                 x_correlation_id: Optional[str] = Header(default=None)
                 ) -> dict[str, Any]:
    return consultation.destinations_depuis(ville,
                                            correlation_id=x_correlation_id)


@routeur.post("/recherche", summary="Chercher des itinéraires")
def chercher(corps: schemas.DemandeRecherche,
             x_correlation_id: Optional[str] = Header(default=None)
             ) -> dict[str, Any]:
    return recherche.rechercher(
        ville_depart=corps.ville_depart, ville_arrivee=corps.ville_arrivee,
        nb_places=corps.nb_places, tri=corps.tri,
        inclure_non_garantis=corps.inclure_non_garantis,
        correlation_id=x_correlation_id or saga.nouvelle_correlation(),
        rafraichir=corps.rafraichir)


@routeur.get("/recherche", summary="Chercher des itinéraires (paramètres d'URL)")
def chercher_get(depart: str = Query(min_length=2),
                 arrivee: str = Query(min_length=2),
                 places: int = Query(default=1, ge=1, le=4),
                 tri: str = Query(default="EQUILIBRE"),
                 inclure_non_garantis: bool = Query(default=True),
                 x_correlation_id: Optional[str] = Header(default=None)
                 ) -> dict[str, Any]:
    return recherche.rechercher(
        ville_depart=depart, ville_arrivee=arrivee, nb_places=places, tri=tri,
        inclure_non_garantis=inclure_non_garantis,
        correlation_id=x_correlation_id or saga.nouvelle_correlation())


@routeur.get("/tarifs", summary="Tarifs directs et composés")
def tarifs(station_id: Optional[str] = Query(default=None),
           x_correlation_id: Optional[str] = Header(default=None)
           ) -> dict[str, Any]:
    return consultation.tarifs(station_id=station_id,
                               correlation_id=x_correlation_id)


@routeur.get("/files-attente", summary="Files d'attente des stations")
def files_attente(station_id: Optional[str] = Query(default=None),
                  destination: Optional[str] = Query(default=None),
                  x_correlation_id: Optional[str] = Header(default=None)
                  ) -> dict[str, Any]:
    return consultation.files_attente(station_id=station_id,
                                      destination=destination,
                                      correlation_id=x_correlation_id)


@routeur.get("/louages", summary="Louages actifs des stations")
def louages(station_id: Optional[str] = Query(default=None),
            destination: Optional[str] = Query(default=None),
            reservables_seulement: bool = Query(default=False),
            x_correlation_id: Optional[str] = Header(default=None)
            ) -> dict[str, Any]:
    return consultation.louages(station_id=station_id, destination=destination,
                                reservables_seulement=reservables_seulement,
                                correlation_id=x_correlation_id)


@routeur.get("/louages/{louage_id}/estimation",
             summary="Estimation d'attente calculée par la station")
def estimation(louage_id: str,
               x_correlation_id: Optional[str] = Header(default=None)
               ) -> dict[str, Any]:
    return consultation.estimation(louage_id, correlation_id=x_correlation_id)


@routeur.get("/estimations", summary="Estimations d'attente par destination")
def estimations(destination: str = Query(min_length=2),
                x_correlation_id: Optional[str] = Header(default=None)
                ) -> dict[str, Any]:
    return consultation.estimations_destination(
        destination, correlation_id=x_correlation_id)


# --------------------------------------------------------------------------- #
# Réservation
# --------------------------------------------------------------------------- #
@routeur.post("/reservations", status_code=status.HTTP_201_CREATED,
              summary="Réserver un itinéraire (orchestration Saga)",
              responses={
                  200: {"description": "Demande déjà traitée "
                                       "(clé d'idempotence rejouée)."},
                  409: {"description": "Itinéraire non réservable ou échec "
                                       "d'orchestration compensé."},
              })
def reserver(corps: schemas.DemandeReservation,
             appelant: Appelant = Depends(voyageur_requis),
             idempotency_key: Optional[str] = Header(default=None,
                                                     alias="Idempotency-Key"),
             x_correlation_id: Optional[str] = Header(default=None)
             ) -> JSONResponse:
    """Le statut HTTP dit ce qui s'est passé, le corps dit comment.

    * 201 — les places sont obtenues (bloquées, ou confirmées si demandé) ;
    * 200 — la demande avait déjà été traitée : même voyage, aucune
      nouvelle place ; c'est la réponse au double envoi ;
    * 409 — l'orchestration a échoué ; le corps décrit l'échec et l'état de
      la compensation, car le voyageur doit savoir si ses places ont bien
      été rendues.
    """
    deja_traitee = (idempotency_key is not None
                    and depot_workflows.par_cle_idempotence(
                        idempotency_key) is not None)
    workflow = saga.reserver_itineraire(
        itineraire=corps.itineraire, nom_passager=corps.nom_passager,
        nb_places=corps.nb_places, telephone=corps.telephone,
        voyageur_id=appelant.voyageur_id, cle_idempotence=idempotency_key,
        correlation_id=x_correlation_id, confirmer=corps.confirmer)
    charge = workflow.dict()

    if deja_traitee:
        statut = status.HTTP_200_OK
    elif workflow.etat in (modele_workflow.PLACES_BLOQUEES,
                           modele_workflow.CONFIRME):
        statut = status.HTTP_201_CREATED
    else:
        statut = status.HTTP_409_CONFLICT
    return JSONResponse(status_code=statut,
                        content=jsonable_encoder(charge))


@routeur.get("/voyages", summary="Mes voyages")
def mes_voyages(etat: Optional[str] = Query(default=None),
                limite: int = Query(default=30, ge=1, le=200),
                appelant: Appelant = Depends(voyageur_requis)
                ) -> dict[str, Any]:
    # L'administration voit tous les voyages ; un voyageur ne voit que les siens.
    voyageur_id = None if appelant.est_admin else appelant.voyageur_id
    return voyages.mes_voyages(voyageur_id=voyageur_id, limite=limite,
                               etat=etat)


@routeur.get("/voyages/{workflow_id}", summary="Détail d'un voyage")
def detail_voyage(workflow_id: str,
                  rafraichir: bool = Query(default=True),
                  appelant: Appelant = Depends(voyageur_requis)
                  ) -> dict[str, Any]:
    donnees = voyages.detail(workflow_id, rafraichir=rafraichir)
    _verifier_proprietaire(donnees, appelant)
    return donnees


@routeur.post("/voyages/{workflow_id}/confirmer",
              summary="Confirmer les places bloquées d'un voyage")
def confirmer_voyage(workflow_id: str,
                     appelant: Appelant = Depends(voyageur_requis)
                     ) -> dict[str, Any]:
    _verifier_proprietaire(saga.etat_workflow(workflow_id), appelant)
    return saga.confirmer_workflow(workflow_id).dict()


@routeur.delete("/voyages/{workflow_id}",
                summary="Annuler un voyage (compensation des places)")
def annuler_voyage(workflow_id: str,
                   motif: Optional[str] = Query(default=None, max_length=200),
                   appelant: Appelant = Depends(voyageur_requis)
                   ) -> dict[str, Any]:
    """Annule un voyage : la plateforme libère les places chez les stations.

    Le motif est un paramètre d'URL plutôt qu'un corps de requête : un DELETE
    porteur de corps est mal pris en charge par certains clients HTTP.
    """
    _verifier_proprietaire(saga.etat_workflow(workflow_id), appelant)
    return saga.annuler_workflow(
        workflow_id,
        motif or "annulation demandée par le voyageur").dict()


@routeur.post("/reservations/{code}/check-in",
              summary="Enregistrer sa présence à la station")
def check_in(code: str, appelant: Appelant = Depends(voyageur_requis),
             x_correlation_id: Optional[str] = Header(default=None)
             ) -> dict[str, Any]:
    return voyages.check_in(code, correlation_id=x_correlation_id)


# --------------------------------------------------------------------------- #
# Notifications et intentions
# --------------------------------------------------------------------------- #
@routeur.get("/notifications", summary="Mes notifications")
def lister_notifications(limite: int = Query(default=50, ge=1, le=300),
                         depuis_id: Optional[int] = Query(default=None),
                         non_lues_seulement: bool = Query(default=False),
                         appelant: Appelant = Depends(voyageur_requis)
                         ) -> dict[str, Any]:
    destinataire = str(appelant.voyageur_id or "*")
    return {
        "destinataire": destinataire,
        "dernier_id": notifications.dernier_identifiant(),
        "notifications": notifications.lister(
            destinataire=destinataire, limite=limite, depuis_id=depuis_id,
            non_lues_seulement=non_lues_seulement),
    }


@routeur.post("/notifications/{notification_id}/lue",
              summary="Marquer une notification comme lue")
def marquer_lue(notification_id: int,
                _: Appelant = Depends(voyageur_requis)) -> dict[str, Any]:
    return {"notification_id": notification_id,
            "marquee": notifications.marquer_lue(notification_id)}


@routeur.post("/intentions", status_code=status.HTTP_201_CREATED,
              summary="Déclarer une intention de voyage non satisfaite")
def declarer_intention(corps: schemas.DemandeIntention,
                       _: Optional[Appelant] = Depends(appelant_optionnel),
                       x_correlation_id: Optional[str] = Header(default=None)
                       ) -> dict[str, Any]:
    demande.enregistrer_intention(
        corps.ville_depart, corps.ville_arrivee, corps.nb_places, corps.motif,
        details={"origine": "declaration_voyageur"},
        correlation_id=x_correlation_id,
        date_souhaitee=(corps.date_souhaitee.isoformat()
                        if corps.date_souhaitee else None),
        creneau_souhaite=corps.creneau_souhaite)
    return {"enregistree": True, "ville_depart": corps.ville_depart,
            "ville_arrivee": corps.ville_arrivee, "motif": corps.motif,
            "date_souhaitee": (corps.date_souhaitee.isoformat()
                               if corps.date_souhaitee else None),
            "creneau_souhaite": corps.creneau_souhaite}


def _verifier_proprietaire(voyage: dict[str, Any], appelant: Appelant) -> None:
    """Un voyageur n'accède qu'à ses propres voyages."""
    if appelant.est_admin:
        return
    workflow_voyageur = voyage.get("voyageur_id")
    if workflow_voyageur is None:
        return
    if appelant.voyageur_id != workflow_voyageur:
        raise RessourceIntrouvable(
            f"Voyage « {voyage.get('id')} » introuvable.")
