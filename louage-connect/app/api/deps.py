# -*- coding: utf-8 -*-
"""Dépendances d'authentification et d'autorisation de l'API de la plateforme.

Trois identités possibles :

* **voyageur** — jeton JWT obtenu en s'inscrivant ou en se connectant ;
* **administration technique** — clé d'administration, pour la supervision,
  la simulation et la réinitialisation ;
* **station partenaire** — clé de webhook, uniquement pour livrer des
  événements.

La consultation du réseau reste ouverte : elle n'expose que des informations
déjà publiées par les services Web des stations.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from fastapi import Header

from app.core.errors import AccesRefuse, NonAutorise
from app.core.security import (
    ROLE_ADMIN,
    ROLE_VOYAGEUR,
    cle_admin_valide,
    cle_webhook_valide,
    decoder_jeton,
)
from app.repositories import voyageurs as depot_voyageurs


@dataclass
class Appelant:
    identite: str
    role: str
    via: str                      # JWT | CLE_ADMIN | CLE_WEBHOOK
    voyageur_id: Optional[int] = None
    nom_complet: Optional[str] = None

    @property
    def est_admin(self) -> bool:
        return self.role == ROLE_ADMIN


def _depuis_jwt(autorisation: Optional[str]) -> Optional[Appelant]:
    if not autorisation or not autorisation.lower().startswith("bearer "):
        return None
    charge = decoder_jeton(autorisation.split(" ", 1)[1].strip())
    if charge is None:
        return None
    identite = str(charge.get("sub"))
    role = str(charge.get("role") or ROLE_VOYAGEUR)
    voyageur_id = charge.get("vid")

    if role == ROLE_VOYAGEUR:
        # Une signature valide ne suffit pas : le compte doit encore exister.
        # Un jeton resté dans un navigateur après une réinitialisation de la
        # plateforme désigne un voyageur supprimé ; sans ce contrôle,
        # l'orchestrateur tentait d'enregistrer un workflow rattaché à un
        # identifiant absent et la contrainte de clé étrangère faisait
        # échouer la requête en 500 au lieu d'un 401 explicite.
        compte = depot_voyageurs.par_identifiant(identite)
        if compte is None:
            return None
        if voyageur_id is not None and int(compte["id"]) != int(voyageur_id):
            return None
        voyageur_id = int(compte["id"])

    return Appelant(
        identite=identite,
        role=role,
        via="JWT",
        voyageur_id=voyageur_id,
        nom_complet=charge.get("nom"),
    )


async def appelant_optionnel(
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> Optional[Appelant]:
    """Identité si elle est fournie, sans l'exiger (consultation publique)."""
    if cle_admin_valide(x_api_key):
        return Appelant("administration", ROLE_ADMIN, "CLE_ADMIN")
    return _depuis_jwt(authorization)


async def voyageur_requis(
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> Appelant:
    """Opérations engageant une réservation : voyageur identifié ou administration."""
    appelant = await appelant_optionnel(authorization=authorization,
                                        x_api_key=x_api_key)
    if appelant is None:
        raise NonAutorise(
            "Authentification requise : connectez-vous pour réserver "
            "(en-tête Authorization: Bearer).")
    return appelant


async def admin_requis(
    x_api_key: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> Appelant:
    """Supervision, simulation et administration de la plateforme."""
    if cle_admin_valide(x_api_key):
        return Appelant("administration", ROLE_ADMIN, "CLE_ADMIN")
    appelant = _depuis_jwt(authorization)
    if appelant is not None and appelant.est_admin:
        return appelant
    raise AccesRefuse(
        "Clé d'administration requise (en-tête X-API-Key) pour cette "
        "opération.")


async def station_requise(
    x_api_key: Optional[str] = Header(default=None),
    x_station_id: Optional[str] = Header(default=None),
) -> Appelant:
    """Livraison d'un événement par une station partenaire."""
    if not cle_webhook_valide(x_api_key):
        raise NonAutorise(
            "Clé de webhook invalide : l'événement est refusé.")
    if not x_station_id:
        raise AccesRefuse(
            "En-tête X-Station-Id manquant : la station émettrice doit "
            "s'identifier.")
    return Appelant(x_station_id, "STATION_PARTENAIRE", "CLE_WEBHOOK")
