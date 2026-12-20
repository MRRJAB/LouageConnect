# -*- coding: utf-8 -*-
"""Configuration des tests de la station de Sfax.

Les tests utilisent une base de données dédiée : les données de démonstration
et les données de simulation ne sont jamais mélangées.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))

_DB_TEST = Path(tempfile.gettempdir()) / "louageconnect_tests" / "sfax_test.db"
_DB_TEST.parent.mkdir(parents=True, exist_ok=True)
if _DB_TEST.exists():
    _DB_TEST.unlink()

os.environ["SFAX_DB"] = str(_DB_TEST)
os.environ["WEBHOOK_ACTIF"] = "0"
os.environ["DUREE_BLOCAGE_SECONDES"] = "4"
os.environ["DELAI_PRESENTATION_SECONDES"] = "8"
os.environ["INTERVALLE_EXPIRATION"] = "1"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import parametres  # noqa: E402
from app.main import app  # noqa: E402

CLE_SERVICE = {"X-API-Key": parametres.cle_service}
CLE_ADMIN = {"X-API-Key": parametres.cle_admin}


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def jeton_agent(client) -> dict:
    reponse = client.post(
        "/auth/token",
        json={
            "identifiant": "agent.sfax",
            "mot_de_passe": parametres.mot_de_passe_agent_initial,
        },
    )
    assert reponse.status_code == 200, reponse.text
    return {"Authorization": f"Bearer {reponse.json()['access_token']}"}


@pytest.fixture
def louage_libre(client):
    """Retourne un louage EN_REMPLISSAGE disposant de places libres."""
    reponse = client.get("/louages", params={"actifs_seulement": True}, headers=CLE_SERVICE)
    assert reponse.status_code == 200
    for louage in reponse.json():
        if louage["etat"] in ("EN_REMPLISSAGE", "PRESQUE_COMPLET") and (
            louage["disponibilite"]["places_libres"] > 0
            and louage["disponibilite"]["quota_en_ligne_restant"] > 0
        ):
            return louage
    raise AssertionError("Aucun louage réservable dans les données initiales.")
