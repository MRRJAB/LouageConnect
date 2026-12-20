# -*- coding: utf-8 -*-
"""Sécurité de la plateforme : mots de passe et jetons.

Le point délicat vérifié ici est la séparation des deux temps du projet :
l'horloge simulée sert aux délais **métier**, jamais à la validité d'un
jeton. Un jeton daté sur l'horloge simulée serait refusé par la
bibliothèque JWT dès que la simulation avance, puisque celle-ci contrôle
`iat` et `exp` avec l'horloge système.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt

from app.core import clock
from app.core.config import PARAMETRES
from app.core.security import (creer_jeton, decoder_jeton,
                               hacher_mot_de_passe, masquer,
                               verifier_mot_de_passe)


def _charge(jeton: str) -> dict:
    return jwt.decode(jeton, PARAMETRES.jwt_secret, algorithms=["HS256"])


# --------------------------------------------------------------------------- #
# Mots de passe
# --------------------------------------------------------------------------- #
def test_empreinte_salee_et_verifiable():
    empreinte = hacher_mot_de_passe("mot-de-passe-voyageur")
    assert "mot-de-passe-voyageur" not in empreinte
    assert empreinte.startswith("pbkdf2_sha256$240000$")
    assert verifier_mot_de_passe("mot-de-passe-voyageur", empreinte)
    assert not verifier_mot_de_passe("Mot-de-passe-voyageur", empreinte)


def test_deux_empreintes_du_meme_mot_de_passe_diffèrent():
    """Sel aléatoire par compte : deux comptes n'ont pas la même empreinte."""
    assert hacher_mot_de_passe("identique") != hacher_mot_de_passe("identique")


def test_masquage_des_secrets():
    masque = masquer("dev-cle-admin-louageconnect")
    assert "admin" not in masque
    assert masquer(None) and masquer("") 


# --------------------------------------------------------------------------- #
# Jetons
# --------------------------------------------------------------------------- #
def test_jeton_porte_identite_et_se_decode():
    jeton, duree = creer_jeton("voyageur.test", "VOYAGEUR", "Voyageur Test", 42)
    assert duree == PARAMETRES.jwt_duree_s
    charge = decoder_jeton(jeton)
    assert charge is not None
    assert charge["sub"] == "voyageur.test"
    assert charge["role"] == "VOYAGEUR"
    assert charge["vid"] == 42


def test_jeton_signe_avec_un_autre_secret_est_refuse():
    faux = jwt.encode({"sub": "intrus", "role": "ADMIN_TECHNIQUE",
                       "exp": int(datetime.now(timezone.utc).timestamp()) + 60},
                      "mauvais-secret", algorithm="HS256")
    assert decoder_jeton(faux) is None


def test_jeton_expire_est_refuse():
    expire = jwt.encode({"sub": "voyageur.test", "role": "VOYAGEUR",
                         "exp": int(datetime.now(timezone.utc).timestamp()) - 1},
                        PARAMETRES.jwt_secret, algorithm="HS256")
    assert decoder_jeton(expire) is None


def test_jeton_sans_expiration_est_refuse():
    sans_exp = jwt.encode({"sub": "voyageur.test", "role": "VOYAGEUR"},
                          PARAMETRES.jwt_secret, algorithm="HS256")
    assert decoder_jeton(sans_exp) is None


def test_jeton_date_sur_l_horloge_reelle_meme_en_simulation():
    """Régression : une horloge simulée avancée ne doit pas casser les jetons.

    Observé en exécutant le simulateur : l'horloge des trois services avance
    de plusieurs heures, et tout voyageur créé pendant la simulation voyait
    sa réservation refusée en 401, le jeton portant un `iat` situé dans le
    futur de l'horloge système.
    """
    avance = datetime.now(timezone.utc) + timedelta(hours=3)
    clock.configurer(avance, vitesse=1.0)
    try:
        assert clock.maintenant() > datetime.now(timezone.utc) + timedelta(hours=2)
        jeton, _ = creer_jeton("voyageur.simulation", "VOYAGEUR", "Simulation")
        charge = _charge(jeton)
        reel = datetime.now(timezone.utc).timestamp()
        # Le jeton est daté maintenant, pas dans trois heures.
        assert abs(charge["iat"] - reel) < 60
        assert charge["exp"] - reel > PARAMETRES.jwt_duree_s - 60
        # Et il reste accepté par le vérificateur.
        assert decoder_jeton(jeton) is not None
    finally:
        clock.reinitialiser()
