# -*- coding: utf-8 -*-
"""Comptes voyageurs de la plateforme.

Les voyageurs appartiennent à la plateforme : c'est la seule donnée métier
dont elle soit propriétaire. Les stations n'en savent rien — elles reçoivent
un nom de passager et un nombre de places, rien de plus, ce qui limite la
diffusion des données personnelles au strict nécessaire.
"""
from __future__ import annotations

from typing import Any, Optional

from app.core import clock, db
from app.core.errors import ConflitVoyageur, RessourceIntrouvable
from app.core.security import (
    ROLE_VOYAGEUR,
    hacher_mot_de_passe,
    verifier_mot_de_passe,
)


def _dict(ligne: Any) -> dict[str, Any]:
    """Vue d'un voyageur sans son empreinte de mot de passe."""
    return {
        "id": int(ligne["id"]),
        "identifiant": ligne["identifiant"],
        "nom_complet": ligne["nom_complet"],
        "telephone": ligne["telephone"],
        "role": ligne["role"],
        "cree_le": ligne["cree_le"],
        "actif": bool(ligne["actif"]),
    }


def creer(identifiant: str, nom_complet: str, mot_de_passe: str,
          telephone: Optional[str] = None,
          role: str = ROLE_VOYAGEUR) -> dict[str, Any]:
    if par_identifiant(identifiant) is not None:
        raise ConflitVoyageur(
            f"L'identifiant « {identifiant} » est déjà utilisé.")
    identifiant_cree = db.ecrire(
        """
        INSERT INTO voyageurs
            (identifiant, nom_complet, telephone, mot_de_passe, role, cree_le)
        VALUES (?,?,?,?,?,?)
        """,
        (identifiant, nom_complet, telephone,
         hacher_mot_de_passe(mot_de_passe), role, clock.iso()))
    return obtenir(int(identifiant_cree))


def obtenir(voyageur_id: int) -> dict[str, Any]:
    ligne = db.lire_un("SELECT * FROM voyageurs WHERE id = ?", (voyageur_id,))
    if ligne is None:
        raise RessourceIntrouvable(f"Voyageur {voyageur_id} introuvable.")
    return _dict(ligne)


def par_identifiant(identifiant: str) -> Optional[dict[str, Any]]:
    ligne = db.lire_un("SELECT * FROM voyageurs WHERE identifiant = ?",
                       (identifiant,))
    return _dict(ligne) if ligne else None


def authentifier(identifiant: str, mot_de_passe: str
                 ) -> Optional[dict[str, Any]]:
    """Vérifie les identifiants ; retourne ``None`` sans préciser la cause.

    Ne pas distinguer « compte inconnu » de « mot de passe incorrect » évite
    de révéler quels comptes existent.
    """
    ligne = db.lire_un("SELECT * FROM voyageurs WHERE identifiant = ?",
                       (identifiant,))
    if ligne is None or not bool(ligne["actif"]):
        return None
    if not verifier_mot_de_passe(mot_de_passe, ligne["mot_de_passe"]):
        return None
    return _dict(ligne)


def lister(limite: int = 100) -> list[dict[str, Any]]:
    return [_dict(ligne) for ligne in db.lire_tous(
        "SELECT * FROM voyageurs ORDER BY id LIMIT ?", (limite,))]


def compter() -> int:
    ligne = db.lire_un("SELECT COUNT(*) AS n FROM voyageurs")
    return int(ligne["n"]) if ligne else 0


def assurer_voyageur(identifiant: str, nom_complet: str, mot_de_passe: str,
                     telephone: Optional[str] = None,
                     role: str = ROLE_VOYAGEUR) -> dict[str, Any]:
    """Crée le compte s'il n'existe pas ; sinon le retourne tel quel.

    Utilisé par le simulateur et par l'initialisation : l'opération est
    rejouable sans effet de bord.
    """
    existant = par_identifiant(identifiant)
    if existant is not None:
        return existant
    return creer(identifiant, nom_complet, mot_de_passe, telephone, role)
