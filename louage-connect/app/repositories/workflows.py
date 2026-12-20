# -*- coding: utf-8 -*-
"""Persistance des workflows d'orchestration.

Chaque transition d'un workflow ou d'une étape est écrite immédiatement : si
la plateforme s'arrête entre deux appels de station, l'état sur disque permet
de savoir exactement ce qui a été fait et ce qu'il reste à défaire.

Les requêtes sont toutes paramétrées ; les écritures passent par une
transaction en verrou immédiat, ce qui sérialise les mises à jour concurrentes
d'un même workflow.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Optional

from app.core import clock, db
from app.core.errors import RessourceIntrouvable
from app.modele.workflow import ETATS_A_REPRENDRE, Etape, Workflow


def _json(valeur: Any) -> str:
    return json.dumps(valeur or {}, ensure_ascii=False)


def _depuis_json(texte: Optional[str]) -> dict[str, Any]:
    if not texte:
        return {}
    try:
        return json.loads(texte)
    except ValueError:
        return {}


# --------------------------------------------------------------------------- #
# Lecture
# --------------------------------------------------------------------------- #
def _etape_depuis_ligne(ligne: sqlite3.Row) -> Etape:
    return Etape(
        id=int(ligne["id"]),
        rang=int(ligne["rang"]),
        station_id=ligne["station_id"],
        protocole=ligne["protocole"],
        operation=ligne["operation"],
        action=ligne["action"],
        etat=ligne["etat"],
        cle_idempotence=ligne["cle_idempotence"],
        requete=_depuis_json(ligne["requete_json"]),
        reponse=_depuis_json(ligne["reponse_json"]),
        reference_station=ligne["reference_station"],
        tentatives=int(ligne["tentatives"]),
        duree_ms=(float(ligne["duree_ms"]) if ligne["duree_ms"] is not None
                  else None),
        erreur_cause=ligne["erreur_cause"],
        erreur_message=ligne["erreur_message"],
        cree_le=ligne["cree_le"],
        maj_le=ligne["maj_le"],
    )


def _workflow_depuis_ligne(ligne: sqlite3.Row,
                           etapes: list[Etape]) -> Workflow:
    return Workflow(
        id=ligne["id"],
        correlation_id=ligne["correlation_id"],
        cle_idempotence=ligne["cle_idempotence"],
        type=ligne["type"],
        etat=ligne["etat"],
        voyageur_id=(int(ligne["voyageur_id"])
                     if ligne["voyageur_id"] is not None else None),
        nom_passager=ligne["nom_passager"],
        telephone=ligne["telephone"],
        nb_places=int(ligne["nb_places"]),
        ville_depart=ligne["ville_depart"],
        ville_arrivee=ligne["ville_arrivee"],
        itineraire=_depuis_json(ligne["itineraire_json"]),
        resultat=_depuis_json(ligne["resultat_json"]),
        echec_code=ligne["echec_code"],
        echec_message=ligne["echec_message"],
        compensation_etat=ligne["compensation_etat"],
        cree_le=ligne["cree_le"],
        maj_le=ligne["maj_le"],
        echeance_le=ligne["echeance_le"],
        termine_le=ligne["termine_le"],
        etapes=etapes,
    )


def charger(workflow_id: str) -> Workflow:
    ligne = db.lire_un("SELECT * FROM workflows WHERE id = ?", (workflow_id,))
    if ligne is None:
        raise RessourceIntrouvable(
            f"Workflow « {workflow_id} » introuvable.")
    etapes = [_etape_depuis_ligne(l) for l in db.lire_tous(
        "SELECT * FROM etapes_workflow WHERE workflow_id = ? ORDER BY rang",
        (workflow_id,))]
    return _workflow_depuis_ligne(ligne, etapes)


def chercher(workflow_id: str) -> Optional[Workflow]:
    try:
        return charger(workflow_id)
    except RessourceIntrouvable:
        return None


def par_cle_idempotence(cle: str) -> Optional[Workflow]:
    """Workflow déjà créé pour cette clé, s'il existe.

    C'est le mécanisme qui rend la demande de réservation rejouable : deux
    envois identiques ne produisent jamais deux voyages.
    """
    ligne = db.lire_un(
        "SELECT id FROM workflows WHERE cle_idempotence = ?", (cle,))
    return charger(ligne["id"]) if ligne else None


def lister(etat: Optional[str] = None, limite: int = 50,
           voyageur_id: Optional[int] = None,
           avec_etapes: bool = False) -> list[Workflow]:
    conditions: list[str] = []
    parametres: list[Any] = []
    if etat:
        conditions.append("etat = ?")
        parametres.append(etat)
    if voyageur_id is not None:
        conditions.append("voyageur_id = ?")
        parametres.append(voyageur_id)
    where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    parametres.append(limite)
    lignes = db.lire_tous(
        f"SELECT * FROM workflows{where} ORDER BY cree_le DESC LIMIT ?",
        parametres)
    workflows = []
    for ligne in lignes:
        etapes = ([_etape_depuis_ligne(l) for l in db.lire_tous(
            "SELECT * FROM etapes_workflow WHERE workflow_id = ? ORDER BY rang",
            (ligne["id"],))] if avec_etapes else [])
        workflows.append(_workflow_depuis_ligne(ligne, etapes))
    return workflows


def a_reprendre() -> list[Workflow]:
    """Workflows laissés en suspens par un arrêt de la plateforme."""
    marqueurs = ",".join("?" for _ in ETATS_A_REPRENDRE)
    lignes = db.lire_tous(
        f"SELECT id FROM workflows WHERE etat IN ({marqueurs}) "
        f"ORDER BY cree_le", list(ETATS_A_REPRENDRE))
    return [charger(ligne["id"]) for ligne in lignes]


# --------------------------------------------------------------------------- #
# Écriture
# --------------------------------------------------------------------------- #
def creer(workflow: Workflow) -> Workflow:
    """Enregistre un workflow et ses étapes avant toute exécution."""
    maintenant = clock.iso()
    workflow.cree_le = workflow.cree_le or maintenant
    workflow.maj_le = maintenant
    with db.transaction() as conn:
        conn.execute(
            """
            INSERT INTO workflows
                (id, correlation_id, cle_idempotence, type, etat, voyageur_id,
                 nom_passager, telephone, nb_places, ville_depart,
                 ville_arrivee, itineraire_json, resultat_json, echec_code,
                 echec_message, compensation_etat, cree_le, maj_le,
                 echeance_le, termine_le)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (workflow.id, workflow.correlation_id, workflow.cle_idempotence,
             workflow.type, workflow.etat, workflow.voyageur_id,
             workflow.nom_passager, workflow.telephone, workflow.nb_places,
             workflow.ville_depart, workflow.ville_arrivee,
             _json(workflow.itineraire), _json(workflow.resultat),
             workflow.echec_code, workflow.echec_message,
             workflow.compensation_etat, workflow.cree_le, workflow.maj_le,
             workflow.echeance_le, workflow.termine_le))
        for etape in workflow.etapes:
            etape.cree_le = etape.cree_le or maintenant
            etape.maj_le = maintenant
            curseur = conn.execute(
                """
                INSERT INTO etapes_workflow
                    (workflow_id, rang, station_id, protocole, operation,
                     action, etat, cle_idempotence, requete_json,
                     reponse_json, reference_station, tentatives, duree_ms,
                     erreur_cause, erreur_message, cree_le, maj_le)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (workflow.id, etape.rang, etape.station_id, etape.protocole,
                 etape.operation, etape.action, etape.etat,
                 etape.cle_idempotence, _json(etape.requete),
                 _json(etape.reponse), etape.reference_station,
                 etape.tentatives, etape.duree_ms, etape.erreur_cause,
                 etape.erreur_message, etape.cree_le, etape.maj_le))
            etape.id = curseur.lastrowid
    return workflow


def enregistrer_etat(workflow: Workflow, etat: Optional[str] = None,
                     echec_code: Optional[str] = None,
                     echec_message: Optional[str] = None,
                     compensation_etat: Optional[str] = None,
                     resultat: Optional[dict[str, Any]] = None,
                     echeance_le: Optional[str] = None,
                     termine: bool = False) -> Workflow:
    """Met à jour un workflow et l'écrit immédiatement."""
    if etat:
        workflow.etat = etat
    if echec_code is not None:
        workflow.echec_code = echec_code
    if echec_message is not None:
        workflow.echec_message = echec_message
    if compensation_etat is not None:
        workflow.compensation_etat = compensation_etat
    if resultat is not None:
        workflow.resultat = resultat
    if echeance_le is not None:
        workflow.echeance_le = echeance_le
    workflow.maj_le = clock.iso()
    if termine and not workflow.termine_le:
        workflow.termine_le = workflow.maj_le

    db.ecrire(
        """
        UPDATE workflows
           SET etat = ?, echec_code = ?, echec_message = ?,
               compensation_etat = ?, resultat_json = ?, maj_le = ?,
               echeance_le = ?, termine_le = ?
         WHERE id = ?
        """,
        (workflow.etat, workflow.echec_code, workflow.echec_message,
         workflow.compensation_etat, _json(workflow.resultat), workflow.maj_le,
         workflow.echeance_le, workflow.termine_le, workflow.id))
    return workflow


def enregistrer_etape(workflow_id: str, etape: Etape) -> Etape:
    """Écrit l'état d'une étape (y compris ses erreurs et sa durée mesurée)."""
    etape.maj_le = clock.iso()
    db.ecrire(
        """
        UPDATE etapes_workflow
           SET etat = ?, cle_idempotence = ?, requete_json = ?,
               reponse_json = ?, reference_station = ?, tentatives = ?,
               duree_ms = ?, erreur_cause = ?, erreur_message = ?, maj_le = ?
         WHERE workflow_id = ? AND rang = ?
        """,
        (etape.etat, etape.cle_idempotence, _json(etape.requete),
         _json(etape.reponse), etape.reference_station, etape.tentatives,
         etape.duree_ms, etape.erreur_cause, etape.erreur_message,
         etape.maj_le, workflow_id, etape.rang))
    return etape


# --------------------------------------------------------------------------- #
# Réservations suivies
# --------------------------------------------------------------------------- #
def suivre_reservation(code: str, station_id: str, workflow_id: Optional[str],
                       louage_id: str, segment: int, ville_depart: str,
                       ville_arrivee: str, nb_places: int, etat: str,
                       tarif_total_dt: float,
                       expire_le: Optional[str] = None) -> None:
    """Mémorise la référence d'une réservation détenue par une station.

    Seule la référence est conservée : la place elle-même reste la propriété
    de la station, qui demeure la seule source de vérité sur son état.
    """
    maintenant = clock.iso()
    db.ecrire(
        """
        INSERT INTO reservations_suivies
            (code, station_id, workflow_id, louage_id, segment, ville_depart,
             ville_arrivee, nb_places, etat_connu, tarif_total_dt, cree_le,
             maj_le, expire_le)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(code) DO UPDATE SET
            etat_connu = excluded.etat_connu,
            maj_le     = excluded.maj_le,
            expire_le  = excluded.expire_le
        """,
        (code, station_id, workflow_id, louage_id, segment, ville_depart,
         ville_arrivee, nb_places, etat, tarif_total_dt, maintenant,
         maintenant, expire_le))


def majorer_etat_reservation(code: str, etat: str,
                             expire_le: Optional[str] = None) -> None:
    db.ecrire(
        "UPDATE reservations_suivies SET etat_connu = ?, maj_le = ?, "
        "expire_le = COALESCE(?, expire_le) WHERE code = ?",
        (etat, clock.iso(), expire_le, code))


def reservations_suivies(workflow_id: Optional[str] = None,
                         limite: int = 100) -> list[dict[str, Any]]:
    if workflow_id:
        lignes = db.lire_tous(
            "SELECT * FROM reservations_suivies WHERE workflow_id = ? "
            "ORDER BY segment", (workflow_id,))
    else:
        lignes = db.lire_tous(
            "SELECT * FROM reservations_suivies ORDER BY cree_le DESC LIMIT ?",
            (limite,))
    return [dict(ligne) for ligne in lignes]


def reservation_suivie(code: str) -> Optional[dict[str, Any]]:
    ligne = db.lire_un(
        "SELECT * FROM reservations_suivies WHERE code = ?", (code,))
    return dict(ligne) if ligne else None


# --------------------------------------------------------------------------- #
# Indicateurs
# --------------------------------------------------------------------------- #
def statistiques() -> dict[str, Any]:
    """Compte des workflows par état, et qualité de la compensation."""
    etats = db.lire_tous(
        "SELECT etat, COUNT(*) AS n FROM workflows GROUP BY etat")
    compensations = db.lire_tous(
        "SELECT compensation_etat, COUNT(*) AS n FROM workflows "
        "WHERE compensation_etat IS NOT NULL GROUP BY compensation_etat")
    total = db.lire_un("SELECT COUNT(*) AS n FROM workflows")
    etapes = db.lire_tous(
        "SELECT action, etat, COUNT(*) AS n FROM etapes_workflow "
        "GROUP BY action, etat")
    return {
        "workflows": int(total["n"]) if total else 0,
        "par_etat": {ligne["etat"]: int(ligne["n"]) for ligne in etats},
        "compensations": {ligne["compensation_etat"]: int(ligne["n"])
                          for ligne in compensations},
        "etapes": [{"action": l["action"], "etat": l["etat"],
                    "nombre": int(l["n"])} for l in etapes],
    }
