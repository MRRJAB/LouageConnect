# -*- coding: utf-8 -*-
"""Dépendances d'authentification et d'autorisation de l'API REST."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from fastapi import Header

from app.core.config import parametres
from app.core.errors import AccesRefuse, NonAutorise
from app.core.security import (
    ROLE_ADMIN,
    ROLE_AGENT,
    cle_admin_valide,
    cle_service_valide,
    decoder_jeton,
)


@dataclass
class Appelant:
    identite: str
    role: str
    via: str  # JWT | CLE_SERVICE | CLE_ADMIN

    @property
    def est_agent(self) -> bool:
        return self.role in (ROLE_AGENT, ROLE_ADMIN)


def _depuis_jwt(autorisation: Optional[str]) -> Optional[Appelant]:
    if not autorisation or not autorisation.lower().startswith("bearer "):
        return None
    charge = decoder_jeton(autorisation.split(" ", 1)[1].strip())
    if charge is None:
        return None
    if charge.get("station") != parametres.station_id:
        return None
    return Appelant(
        identite=str(charge.get("sub")), role=str(charge.get("role", "")), via="JWT"
    )


async def appelant_lecture(
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> Appelant:
    """Lecture des données de la station : plateforme partenaire ou agent."""
    if cle_service_valide(x_api_key):
        return Appelant("louage-connect", "SERVICE_PARTENAIRE", "CLE_SERVICE")
    if cle_admin_valide(x_api_key):
        return Appelant("administration", ROLE_ADMIN, "CLE_ADMIN")
    appelant = _depuis_jwt(authorization)
    if appelant is not None:
        return appelant
    raise NonAutorise(
        "Fournissez une clé de service (en-tête X-API-Key) ou un jeton d'agent."
    )


async def appelant_reservation(
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> Appelant:
    """Opérations de réservation : plateforme partenaire ou agent de la station."""
    return await appelant_lecture(authorization=authorization, x_api_key=x_api_key)


async def agent_requis(
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> Appelant:
    """Opérations d'exploitation réservées aux agents de CETTE station.

    Un agent d'une autre station ne peut pas modifier les données d'ici : le
    jeton porte l'identifiant de station et il est vérifié.
    """
    if cle_admin_valide(x_api_key):
        return Appelant("administration", ROLE_ADMIN, "CLE_ADMIN")
    appelant = _depuis_jwt(authorization)
    if appelant is None:
        raise NonAutorise("Jeton d'agent requis pour cette opération.")
    if not appelant.est_agent:
        raise AccesRefuse(
            f"Le rôle « {appelant.role} » ne permet pas d'exploiter la station."
        )
    return appelant


async def admin_requis(
    x_api_key: Optional[str] = Header(default=None),
) -> Appelant:
    """Administration et simulation : clé d'administration obligatoire."""
    if not cle_admin_valide(x_api_key):
        raise AccesRefuse(
            "Clé d'administration requise (en-tête X-API-Key) pour cette opération."
        )
    return Appelant("administration", ROLE_ADMIN, "CLE_ADMIN")
