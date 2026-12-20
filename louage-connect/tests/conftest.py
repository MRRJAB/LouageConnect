# -*- coding: utf-8 -*-
"""Configuration des tests de la plateforme.

La base de données de test est créée dans un répertoire temporaire : les tests
ne touchent jamais ``data/louageconnect.db``. Les variables d'environnement
sont posées **avant** l'import de l'application, car les paramètres sont lus
au chargement du module de configuration.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))

_REPERTOIRE = Path(tempfile.mkdtemp(prefix="louageconnect-tests-"))
os.environ["LC_BASE"] = str(_REPERTOIRE / "louageconnect-test.db")
os.environ.setdefault("LC_JOURNAL_CORPS", "1")

import pytest  # noqa: E402  (après la configuration de l'environnement)

from app.core import db, journal  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def base_de_test():
    """Schéma créé une fois pour la session de tests."""
    db.initialiser_schema()
    yield
    db.fermer()


@pytest.fixture(autouse=True)
def journal_vide():
    """Chaque test démarre avec un journal d'appels vierge."""
    journal.vider()
    yield
