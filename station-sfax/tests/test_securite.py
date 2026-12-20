# -*- coding: utf-8 -*-
"""Sécurité de la station de Sfax : mots de passe et jetons d'agent.

Même exigence que sur la plateforme : l'horloge simulée pilote les délais
métier, pas la validité des sessions.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt

from app.core import clock
from app.core.config import parametres
from app.core.security import (creer_jeton, decoder_jeton,
                               hacher_mot_de_passe, verifier_mot_de_passe)


def test_empreinte_salee_et_verifiable():
    empreinte = hacher_mot_de_passe("agent-sfax-2026")
    assert "agent-sfax-2026" not in empreinte
    assert verifier_mot_de_passe("agent-sfax-2026", empreinte)
    assert not verifier_mot_de_passe("agent-sfax-2025", empreinte)


def test_jeton_porte_la_station_et_le_role():
    jeton, duree = creer_jeton("agent.sfax", "AGENT", "Agent de Sfax")
    assert duree == parametres.jwt_duree_minutes * 60
    charge = decoder_jeton(jeton)
    assert charge is not None
    assert charge["sub"] == "agent.sfax"
    assert charge["role"] == "AGENT"
    assert charge["station"] == parametres.station_id


def test_jeton_dune_autre_signature_est_refuse():
    faux = jwt.encode({"sub": "intrus", "role": "AGENT",
                       "exp": int(datetime.now(timezone.utc).timestamp()) + 60},
                      "mauvais-secret", algorithm=parametres.jwt_algorithme)
    assert decoder_jeton(faux) is None


def test_jeton_expire_est_refuse():
    expire = jwt.encode({"sub": "agent.sfax", "role": "AGENT",
                         "exp": int(datetime.now(timezone.utc).timestamp()) - 1},
                        parametres.jwt_secret, algorithm=parametres.jwt_algorithme)
    assert decoder_jeton(expire) is None


def test_jeton_date_sur_l_horloge_reelle_meme_en_simulation():
    """Régression : un agent qui se connecte pendant une simulation.

    L'horloge de la station est calée par la plateforme pendant une
    simulation accélérée. Un jeton daté sur cette horloge porterait un `iat`
    futur, que la bibliothèque JWT refuse en comparant à l'horloge système.
    """
    clock.configurer(datetime.now(timezone.utc) + timedelta(hours=3), vitesse=1.0)
    try:
        jeton, _ = creer_jeton("agent.sfax", "AGENT", "Agent de Sfax")
        charge = jwt.decode(jeton, parametres.jwt_secret,
                            algorithms=[parametres.jwt_algorithme])
        reel = datetime.now(timezone.utc).timestamp()
        assert abs(charge["iat"] - reel) < 60
        assert decoder_jeton(jeton) is not None
    finally:
        clock.reinitialiser()
