# -*- coding: utf-8 -*-
"""Horloge de la plateforme.

Identique, volontairement, à celle des deux stations : en fonctionnement
normal c'est l'horloge système ; pendant une simulation accélérée le
simulateur cale la même référence et la même vitesse sur les trois
applications, afin que les délais d'expiration, de présentation, de départ et
les marges de correspondance restent cohérents entre elles.

Toutes les dates persistées utilisent cette horloge (UTC, ISO-8601).
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

FORMAT_ISO = "%Y-%m-%dT%H:%M:%S.%f%z"


@dataclass
class EtatHorloge:
    vitesse: float = 1.0
    reference_reelle: Optional[float] = None  # time.time() au moment du réglage
    reference_simulee: Optional[datetime] = None


_etat = EtatHorloge()


def configurer(reference_simulee: datetime, vitesse: float = 1.0) -> EtatHorloge:
    """Cale l'horloge simulée sur une date de départ et une vitesse."""
    if vitesse <= 0:
        raise ValueError("La vitesse de simulation doit être strictement positive.")
    if reference_simulee.tzinfo is None:
        reference_simulee = reference_simulee.replace(tzinfo=timezone.utc)
    _etat.reference_reelle = time.time()
    _etat.reference_simulee = reference_simulee.astimezone(timezone.utc)
    _etat.vitesse = float(vitesse)
    return _etat


def reinitialiser() -> EtatHorloge:
    _etat.reference_reelle = None
    _etat.reference_simulee = None
    _etat.vitesse = 1.0
    return _etat


def etat() -> dict:
    return {
        "mode": "SIMULE" if _etat.reference_simulee else "REEL",
        "vitesse": _etat.vitesse,
        "reference_simulee": (
            iso(_etat.reference_simulee) if _etat.reference_simulee else None
        ),
        "maintenant": iso(maintenant()),
    }


def maintenant() -> datetime:
    """Date et heure courantes selon l'horloge active (UTC)."""
    if _etat.reference_simulee is None or _etat.reference_reelle is None:
        return datetime.now(timezone.utc)
    ecoule_reel = time.time() - _etat.reference_reelle
    return _etat.reference_simulee + timedelta(seconds=ecoule_reel * _etat.vitesse)


def iso(moment: Optional[datetime] = None) -> str:
    moment = moment or maintenant()
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).isoformat()


def depuis_iso(valeur: Optional[str]) -> Optional[datetime]:
    if not valeur:
        return None
    texte = valeur.replace("Z", "+00:00")
    moment = datetime.fromisoformat(texte)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def dans(secondes: float) -> datetime:
    """Instant situé `secondes` (en temps simulé) après maintenant."""
    return maintenant() + timedelta(seconds=secondes)


def est_depasse(echeance_iso: Optional[str]) -> bool:
    echeance = depuis_iso(echeance_iso)
    if echeance is None:
        return False
    return maintenant() >= echeance


def creneau_horaire(moment: Optional[datetime] = None) -> int:
    """Heure de la journée (0-23) servant de créneau d'agrégation."""
    return (moment or maintenant()).hour


def jour_semaine(moment: Optional[datetime] = None) -> int:
    """Jour de la semaine, 0 = lundi."""
    return (moment or maintenant()).weekday()


def pause_simulee(secondes: float) -> float:
    """Durée réelle à attendre pour laisser passer `secondes` de temps simulé."""
    return secondes / _etat.vitesse if _etat.vitesse else secondes
