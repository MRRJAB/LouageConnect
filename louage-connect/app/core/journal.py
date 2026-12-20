# -*- coding: utf-8 -*-
"""Journal technique des appels de services Web.

Chaque appel SOAP ou REST réellement émis vers une station y laisse une trace :
opération, adresse, durée **mesurée**, succès ou cause d'échec, identifiant de
corrélation, et si la configuration le permet les messages bruts (enveloppe
SOAP, corps JSON). C'est la source unique du tableau de bord technique : aucune
métrique n'y est simulée.

Deux supports complémentaires :

* un tampon circulaire en mémoire, pour l'affichage temps réel ;
* la table ``journal_appels``, pour l'analyse après coup et les expériences.
"""
from __future__ import annotations

import logging
import re
import threading
from collections import deque
from dataclasses import asdict, dataclass
from typing import Any, Callable, Optional

from app.core import clock, db
from app.core.config import PARAMETRES

LOGGER = logging.getLogger("louageconnect.appels")

#: Motifs masqués avant toute journalisation ou diffusion d'un message brut.
_MASQUES = (
    re.compile(r"(<[a-zA-Z0-9]*:?cleService>)([^<]*)(</)", re.I),
    re.compile(r"(<[a-zA-Z0-9]*:?jeton>)([^<]*)(</)", re.I),
    re.compile(r'("(?:mot_de_passe|password|access_token|cle|api_key)"\s*:\s*")([^"]*)(")', re.I),
)


def masquer(texte: Optional[str]) -> Optional[str]:
    """Remplace les secrets par une forme tronquée, jamais lisible."""
    if not texte:
        return texte
    resultat = texte
    for motif in _MASQUES:
        resultat = motif.sub(
            lambda m: m.group(1) + _tronquer(m.group(2)) + m.group(3), resultat)
    return resultat


def _tronquer(valeur: str) -> str:
    if len(valeur) <= 4:
        return "*" * len(valeur)
    return valeur[:2] + "*" * (len(valeur) - 2)


@dataclass
class AppelServiceWeb:
    """Une ligne du journal : un appel de service Web réellement effectué."""

    id: int
    horodatage: str
    station_id: str
    protocole: str
    operation: str
    adresse: str
    succes: bool
    duree_ms: float
    tentative: int = 1
    correlation_id: Optional[str] = None
    workflow_id: Optional[str] = None
    statut_http: Optional[int] = None
    cause: Optional[str] = None
    code_station: Optional[str] = None
    message: Optional[str] = None
    taille_requete: Optional[int] = None
    taille_reponse: Optional[int] = None
    requete_brute: Optional[str] = None
    reponse_brute: Optional[str] = None

    def dict(self, avec_corps: bool = True) -> dict[str, Any]:
        donnees = asdict(self)
        if not avec_corps:
            donnees.pop("requete_brute", None)
            donnees.pop("reponse_brute", None)
        return donnees


_verrou = threading.Lock()
_tampon: deque[AppelServiceWeb] = deque(maxlen=PARAMETRES.journal_appels_max)
_compteur = 0
_abonnes: list[Callable[[AppelServiceWeb], None]] = []


def abonner(rappel: Callable[[AppelServiceWeb], None]) -> None:
    """Enregistre un observateur notifié à chaque appel (diffusion WebSocket)."""
    with _verrou:
        _abonnes.append(rappel)


def _limiter(corps: Optional[str]) -> Optional[str]:
    if corps is None or not PARAMETRES.journal_corps:
        return None
    corps = masquer(corps)
    limite = PARAMETRES.journal_corps_max_octets
    if corps and len(corps) > limite:
        return corps[:limite] + f"\n… [{len(corps) - limite} caractères tronqués]"
    return corps


def enregistrer(station_id: str, protocole: str, operation: str, adresse: str,
                succes: bool, duree_ms: float, tentative: int = 1,
                correlation_id: Optional[str] = None,
                workflow_id: Optional[str] = None,
                statut_http: Optional[int] = None,
                cause: Optional[str] = None,
                code_station: Optional[str] = None,
                message: Optional[str] = None,
                requete_brute: Optional[str] = None,
                reponse_brute: Optional[str] = None,
                persister: bool = True) -> AppelServiceWeb:
    """Consigne un appel de service Web et notifie les observateurs."""
    global _compteur
    with _verrou:
        _compteur += 1
        identifiant = _compteur

    appel = AppelServiceWeb(
        id=identifiant,
        horodatage=clock.iso(),
        station_id=station_id,
        protocole=protocole,
        operation=operation,
        adresse=adresse,
        succes=succes,
        duree_ms=round(duree_ms, 3),
        tentative=tentative,
        correlation_id=correlation_id,
        workflow_id=workflow_id,
        statut_http=statut_http,
        cause=cause,
        code_station=code_station,
        message=masquer(message),
        taille_requete=len(requete_brute) if requete_brute else None,
        taille_reponse=len(reponse_brute) if reponse_brute else None,
        requete_brute=_limiter(requete_brute),
        reponse_brute=_limiter(reponse_brute),
    )

    with _verrou:
        _tampon.append(appel)
        abonnes = list(_abonnes)

    niveau = logging.INFO if succes else logging.WARNING
    LOGGER.log(niveau, "%s %s %s en %.1f ms%s", protocole, station_id, operation,
               appel.duree_ms, "" if succes else f" — ÉCHEC {cause}: {appel.message}")

    if persister:
        try:
            _persister(appel)
        except Exception as erreur:  # la journalisation ne doit jamais casser l'appel
            LOGGER.debug("Journal non persisté : %s", erreur)

    for rappel in abonnes:
        try:
            rappel(appel)
        except Exception as erreur:
            LOGGER.debug("Observateur du journal en erreur : %s", erreur)

    return appel


def _persister(appel: AppelServiceWeb) -> None:
    db.ecrire(
        """
        INSERT INTO journal_appels
            (correlation_id, workflow_id, station_id, protocole, operation,
             adresse, tentative, succes, statut_http, cause, code_station,
             message, duree_ms, taille_requete, taille_reponse,
             requete_brute, reponse_brute, horodatage)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (appel.correlation_id, appel.workflow_id, appel.station_id, appel.protocole,
         appel.operation, appel.adresse, appel.tentative, 1 if appel.succes else 0,
         appel.statut_http, appel.cause, appel.code_station, appel.message,
         appel.duree_ms, appel.taille_requete, appel.taille_reponse,
         appel.requete_brute, appel.reponse_brute, appel.horodatage),
    )


def derniers(limite: int = 100, station_id: Optional[str] = None,
             correlation_id: Optional[str] = None, succes: Optional[bool] = None,
             avec_corps: bool = False) -> list[dict[str, Any]]:
    """Derniers appels consignés, du plus récent au plus ancien."""
    with _verrou:
        appels = list(_tampon)
    appels.reverse()
    resultat = []
    for appel in appels:
        if station_id and appel.station_id != station_id:
            continue
        if correlation_id and appel.correlation_id != correlation_id:
            continue
        if succes is not None and appel.succes != succes:
            continue
        resultat.append(appel.dict(avec_corps=avec_corps))
        if len(resultat) >= limite:
            break
    return resultat


def statistiques() -> dict[str, Any]:
    """Indicateurs techniques calculés sur les appels réellement effectués."""
    with _verrou:
        appels = list(_tampon)
    if not appels:
        return {"appels": 0, "message": "Aucun appel de service Web effectué "
                                        "depuis le démarrage de la plateforme."}

    par_station: dict[str, dict[str, Any]] = {}
    for appel in appels:
        cle = f"{appel.station_id}/{appel.protocole}"
        entree = par_station.setdefault(cle, {
            "station_id": appel.station_id, "protocole": appel.protocole,
            "appels": 0, "succes": 0, "echecs": 0, "durees": [],
            "causes": {}})
        entree["appels"] += 1
        entree["durees"].append(appel.duree_ms)
        if appel.succes:
            entree["succes"] += 1
        else:
            entree["echecs"] += 1
            if appel.cause:
                entree["causes"][appel.cause] = entree["causes"].get(appel.cause, 0) + 1

    stations = []
    for entree in par_station.values():
        durees = sorted(entree.pop("durees"))
        entree["duree_moyenne_ms"] = round(sum(durees) / len(durees), 2)
        entree["duree_min_ms"] = round(durees[0], 2)
        entree["duree_max_ms"] = round(durees[-1], 2)
        entree["duree_p95_ms"] = round(durees[min(len(durees) - 1,
                                                  int(0.95 * len(durees)))], 2)
        entree["taux_succes"] = round(entree["succes"] / entree["appels"], 4)
        stations.append(entree)

    durees_globales = sorted(a.duree_ms for a in appels)
    return {
        "appels": len(appels),
        "succes": sum(1 for a in appels if a.succes),
        "echecs": sum(1 for a in appels if not a.succes),
        "duree_moyenne_ms": round(sum(durees_globales) / len(durees_globales), 2),
        "duree_p95_ms": round(durees_globales[min(len(durees_globales) - 1,
                                                  int(0.95 * len(durees_globales)))], 2),
        "fenetre": {
            "taille_max": _tampon.maxlen,
            "depuis": appels[0].horodatage,
            "jusqua": appels[-1].horodatage,
        },
        "par_station": sorted(stations, key=lambda e: e["station_id"]),
    }


def vider() -> None:
    """Vide le tampon mémoire (utilisé par les tests et les expériences)."""
    with _verrou:
        _tampon.clear()
