# -*- coding: utf-8 -*-
"""Sécurité de la plateforme : mots de passe, jetons, clés.

Mêmes choix que dans les deux stations, pour que l'ensemble du projet soit
cohérent :

* mots de passe dérivés par PBKDF2-HMAC-SHA256, 240 000 itérations, sel
  aléatoire par compte — jamais de mot de passe stocké en clair ni de simple
  empreinte ;
* comparaisons à temps constant ;
* jetons JWT HS256 signés avec un secret fourni par l'environnement ;
* clés d'administration et de webhook distinctes, pour que la compromission
  de l'une n'ouvre pas l'autre.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from datetime import datetime, timezone
from typing import Any, Optional

import jwt

from app.core.config import PARAMETRES

ITERATIONS = 240_000
ALGORITHME = "pbkdf2_sha256"

ROLE_VOYAGEUR = "VOYAGEUR"
ROLE_ADMIN = "ADMIN_TECHNIQUE"
ROLES = (ROLE_VOYAGEUR, ROLE_ADMIN)


# --------------------------------------------------------------------------- #
# Mots de passe
# --------------------------------------------------------------------------- #
def hacher_mot_de_passe(mot_de_passe: str) -> str:
    sel = secrets.token_bytes(16)
    empreinte = hashlib.pbkdf2_hmac("sha256", mot_de_passe.encode("utf-8"),
                                    sel, ITERATIONS, dklen=32)
    return (f"{ALGORITHME}${ITERATIONS}$"
            f"{base64.b64encode(sel).decode()}$"
            f"{base64.b64encode(empreinte).decode()}")


def verifier_mot_de_passe(mot_de_passe: str, stocke: str) -> bool:
    try:
        algorithme, iterations, sel_b64, empreinte_b64 = stocke.split("$")
        if algorithme != ALGORITHME:
            return False
        sel = base64.b64decode(sel_b64)
        attendue = base64.b64decode(empreinte_b64)
        calculee = hashlib.pbkdf2_hmac("sha256", mot_de_passe.encode("utf-8"),
                                       sel, int(iterations),
                                       dklen=len(attendue))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(calculee, attendue)


# --------------------------------------------------------------------------- #
# Jetons
# --------------------------------------------------------------------------- #
def creer_jeton(sujet: str, role: str, nom_complet: str,
                voyageur_id: Optional[int] = None) -> tuple[str, int]:
    """Jeton signé, valable pour la durée configurée.

    Daté sur l'horloge **réelle**, et non sur l'horloge simulée : la durée
    d'une session se compte en temps réel. La bibliothèque JWT contrôle
    `iat` et `exp` avec l'horloge système ; dater un jeton avec une horloge
    simulée avancée le ferait refuser aussitôt (« émis dans le futur »), et
    une horloge reculée prolongerait les sessions. Les délais métier
    (expiration d'un blocage, marge de correspondance) suivent `clock`.
    """
    maintenant = datetime.now(timezone.utc)
    charge = {
        "sub": sujet,
        "role": role,
        "nom": nom_complet,
        "vid": voyageur_id,
        "iss": PARAMETRES.nom,
        "iat": int(maintenant.timestamp()),
        "exp": int(maintenant.timestamp()) + PARAMETRES.jwt_duree_s,
    }
    jeton = jwt.encode(charge, PARAMETRES.jwt_secret, algorithm="HS256")
    return jeton, PARAMETRES.jwt_duree_s


def decoder_jeton(jeton: str) -> Optional[dict[str, Any]]:
    try:
        return jwt.decode(jeton, PARAMETRES.jwt_secret, algorithms=["HS256"],
                          options={"require": ["exp", "sub"]})
    except jwt.PyJWTError:
        return None


# --------------------------------------------------------------------------- #
# Clés
# --------------------------------------------------------------------------- #
def cle_admin_valide(cle: Optional[str]) -> bool:
    return bool(cle) and hmac.compare_digest(cle, PARAMETRES.cle_admin)


def cle_webhook_valide(cle: Optional[str]) -> bool:
    """Clé que les stations présentent pour livrer un événement."""
    return bool(cle) and hmac.compare_digest(cle, PARAMETRES.cle_webhook)


def masquer(valeur: Optional[str]) -> str:
    """Forme journalisable d'un secret : jamais lisible intégralement."""
    if not valeur:
        return "(absent)"
    if len(valeur) <= 4:
        return "*" * len(valeur)
    return valeur[:2] + "*" * (len(valeur) - 2)
