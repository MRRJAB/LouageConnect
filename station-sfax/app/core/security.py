# -*- coding: utf-8 -*-
"""Sécurité de la station de Sfax.

 * mots de passe : PBKDF2-HMAC-SHA256, 240 000 itérations, sel aléatoire ;
 * agents : JWT HS256 (rôle porté par le jeton) ;
 * appels interservices (LouageConnect -> station) : clé de service `X-API-Key` ;
 * opérations d'administration / simulation : clé d'administration distincte.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt

from app.core.config import parametres

ITERATIONS = 240_000
ROLE_AGENT = "AGENT_SFAX"
ROLE_ADMIN = "ADMIN_TECHNIQUE"


# --------------------------------------------------------------------------- #
# Mots de passe
# --------------------------------------------------------------------------- #
def hacher_mot_de_passe(mot_de_passe: str) -> str:
    sel = os.urandom(16)
    empreinte = hashlib.pbkdf2_hmac("sha256", mot_de_passe.encode("utf-8"), sel, ITERATIONS)
    return "pbkdf2_sha256${}${}${}".format(
        ITERATIONS,
        base64.b64encode(sel).decode("ascii"),
        base64.b64encode(empreinte).decode("ascii"),
    )


def verifier_mot_de_passe(mot_de_passe: str, stocke: str) -> bool:
    try:
        algo, iterations, sel_b64, empreinte_b64 = stocke.split("$")
        if algo != "pbkdf2_sha256":
            return False
        sel = base64.b64decode(sel_b64)
        attendu = base64.b64decode(empreinte_b64)
        calcule = hashlib.pbkdf2_hmac(
            "sha256", mot_de_passe.encode("utf-8"), sel, int(iterations)
        )
        return hmac.compare_digest(calcule, attendu)
    except (ValueError, TypeError):
        return False


# --------------------------------------------------------------------------- #
# Jetons JWT
# --------------------------------------------------------------------------- #
def creer_jeton(identifiant: str, role: str, nom_complet: str = "") -> tuple[str, int]:
    """Jeton d'agent signé, daté sur l'horloge **réelle**.

    La durée de validité d'une session est une propriété de sécurité : elle
    se compte en temps réel, jamais en temps simulé. La bibliothèque JWT
    vérifie `iat` et `exp` avec l'horloge système ; les dater avec l'horloge
    simulée produirait des jetons refusés dès que la simulation avance
    (« jeton émis dans le futur »), ou au contraire des sessions prolongées
    par un simple réglage d'horloge. Les délais *métier* (blocage d'une
    place, présentation au guichet, départ) continuent, eux, de suivre
    `clock`.
    """
    duree = timedelta(minutes=parametres.jwt_duree_minutes)
    emis_le = datetime.now(timezone.utc)
    charge = {
        "sub": identifiant,
        "role": role,
        "nom": nom_complet,
        "station": parametres.station_id,
        "iat": int(emis_le.timestamp()),
        "exp": int((emis_le + duree).timestamp()),
    }
    jeton = jwt.encode(charge, parametres.jwt_secret, algorithm=parametres.jwt_algorithme)
    return jeton, int(duree.total_seconds())


def decoder_jeton(jeton: str) -> Optional[dict]:
    try:
        return jwt.decode(
            jeton,
            parametres.jwt_secret,
            algorithms=[parametres.jwt_algorithme],
            options={"require": ["exp", "sub"]},
        )
    except jwt.PyJWTError:
        return None


# --------------------------------------------------------------------------- #
# Clés de service
# --------------------------------------------------------------------------- #
def cle_service_valide(cle: Optional[str]) -> bool:
    return bool(cle) and hmac.compare_digest(cle, parametres.cle_service)


def cle_admin_valide(cle: Optional[str]) -> bool:
    return bool(cle) and hmac.compare_digest(cle, parametres.cle_admin)


def nouveau_code_reservation(prefixe: str = "SFX") -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    corps = "".join(secrets.choice(alphabet) for _ in range(6))
    return f"{prefixe}-{corps}"


def masquer(valeur: Optional[str], visibles: int = 2) -> Optional[str]:
    """Anonymisation utilisée dans les journaux (jamais de donnée en clair)."""
    if not valeur:
        return valeur
    if len(valeur) <= visibles:
        return "*" * len(valeur)
    return valeur[:visibles] + "*" * (len(valeur) - visibles)
