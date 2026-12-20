# -*- coding: utf-8 -*-
"""Tests du catalogue statique des stations partenaires.

Aucun appel réseau : ces tests portent sur la lecture, la validation et
l'interprétation du fichier de configuration, qui remplace tout annuaire
dynamique de services.
"""
from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from app.core import catalogue as module_catalogue
from app.core.errors import RequeteInvalide, RessourceIntrouvable

RACINE = Path(__file__).resolve().parents[1]


def ecrire(tmp_path: Path, contenu: str) -> Path:
    chemin = tmp_path / "stations.yaml"
    chemin.write_text(textwrap.dedent(contenu), encoding="utf-8")
    return chemin


MINIMAL = """
    version_catalogue: "9.9.9"
    defauts:
      delai_lecture_s: 5.0
      tentatives_max: 2
    stations:
      - id: alpha
        nom: "Station Alpha"
        ville: "Alpha"
        protocole: SOAP
        base_url: "http://127.0.0.1:9001"
        adresse_service: "http://127.0.0.1:9001/ws"
        adresse_contrat: "http://127.0.0.1:9001/ws/station.wsdl"
        espace_noms: "http://exemple/alpha"
        authentification:
          type: entete_soap
          champ_cle: cleService
          variable_env: TEST_CLE_ALPHA
          valeur_defaut_dev: "cle-alpha"
        prefixe_identifiant: "alpha"
      - id: beta
        nom: "Station Bêta"
        ville: "Bêta"
        protocole: REST
        actif: false
        delai_lecture_s: 1.5
        base_url: "http://127.0.0.1:9002"
        adresse_service: "http://127.0.0.1:9002"
        adresse_contrat: "http://127.0.0.1:9002/openapi.json"
        authentification:
          champ_cle: "X-API-Key"
          variable_env: TEST_CLE_BETA
          valeur_defaut_dev: "cle-beta"
        prefixe_identifiant: "beta"
    """


# --------------------------------------------------------------------------- #
# Le catalogue livré avec le projet
# --------------------------------------------------------------------------- #
def test_catalogue_du_projet_est_valide() -> None:
    cat = module_catalogue.charger(RACINE / "config" / "stations.yaml")
    assert sorted(cat.identifiants()) == ["gafsa", "sfax"]
    gafsa = cat.station("gafsa")
    sfax = cat.station("sfax")
    assert gafsa.protocole == "SOAP"
    assert sfax.protocole == "REST"
    assert gafsa.adresse_contrat.endswith(".wsdl")
    assert sfax.adresse_contrat.endswith("openapi.json")
    # Les deux stations n'écoutent que sur l'interface locale.
    for station in cat.toutes():
        assert station.adresse_service.startswith("http://127.0.0.1")


def test_catalogue_ne_contient_aucune_donnee_metier() -> None:
    """Le fichier décrit comment joindre un service, pas ce qu'il contient.

    Les destinations, tarifs et disponibilités doivent venir des services Web
    des stations : leur présence dans la configuration serait une duplication
    de données dont la plateforme n'est pas propriétaire.
    """
    texte = (RACINE / "config" / "stations.yaml").read_text(encoding="utf-8")
    # On ignore les commentaires, qui expliquent justement cette règle.
    utile = "\n".join(ligne for ligne in texte.splitlines()
                      if not ligne.strip().startswith("#"))
    for interdit in ("tarif", "destinations:", "places", "louage_id",
                     "Tunis", "Gabès", "Tozeur", "Sousse"):
        assert interdit not in utile, (
            f"« {interdit} » ne doit pas figurer dans le catalogue : "
            f"cette information appartient aux stations.")


def test_aucun_secret_en_clair_de_production() -> None:
    """Les secrets sont référencés par variable d'environnement."""
    cat = module_catalogue.charger(RACINE / "config" / "stations.yaml")
    for station in cat.toutes(actives_seulement=False):
        assert station.authentification.variable_env.startswith("LC_")
        # La valeur de développement est explicitement marquée comme telle.
        assert station.authentification.valeur_defaut_dev.startswith("dev-")


# --------------------------------------------------------------------------- #
# Lecture et validation
# --------------------------------------------------------------------------- #
def test_defauts_et_surcharges(tmp_path: Path) -> None:
    cat = module_catalogue.charger(ecrire(tmp_path, MINIMAL))
    assert cat.version == "9.9.9"
    alpha = cat.station("alpha")
    beta = cat.station("beta")
    assert alpha.politique.delai_lecture_s == 5.0      # valeur par défaut
    assert alpha.politique.tentatives_max == 2
    assert beta.politique.delai_lecture_s == 1.5       # surcharge de la station
    assert beta.politique.tentatives_max == 2


def test_station_inactive_exclue_par_defaut(tmp_path: Path) -> None:
    cat = module_catalogue.charger(ecrire(tmp_path, MINIMAL))
    assert cat.identifiants() == ["alpha"]
    assert cat.identifiants(actives_seulement=False) == ["alpha", "beta"]


def test_recul_exponentiel(tmp_path: Path) -> None:
    cat = module_catalogue.charger(ecrire(tmp_path, MINIMAL))
    politique = cat.station("alpha").politique
    assert politique.attente(1) == pytest.approx(politique.attente_initiale_s)
    assert politique.attente(2) == pytest.approx(politique.attente_initiale_s * 2)
    assert politique.attente(3) == pytest.approx(politique.attente_initiale_s * 4)


def test_identifiants_globaux(tmp_path: Path) -> None:
    cat = module_catalogue.charger(ecrire(tmp_path, MINIMAL))
    assert cat.station("alpha").identifiant_global(12) == "alpha:12"
    station, local = cat.pour_identifiant("beta:7")
    assert station.id == "beta"
    assert local == "7"


def test_identifiant_sans_prefixe_refuse(tmp_path: Path) -> None:
    cat = module_catalogue.charger(ecrire(tmp_path, MINIMAL))
    with pytest.raises(RequeteInvalide):
        cat.pour_identifiant("42")


def test_prefixe_inconnu_refuse(tmp_path: Path) -> None:
    cat = module_catalogue.charger(ecrire(tmp_path, MINIMAL))
    with pytest.raises(RessourceIntrouvable):
        cat.pour_identifiant("gamma:1")


def test_station_inconnue_refuse(tmp_path: Path) -> None:
    cat = module_catalogue.charger(ecrire(tmp_path, MINIMAL))
    with pytest.raises(RessourceIntrouvable):
        cat.station("gamma")


def test_fichier_absent(tmp_path: Path) -> None:
    with pytest.raises(RequeteInvalide):
        module_catalogue.charger(tmp_path / "inexistant.yaml")


def test_protocole_non_pris_en_charge(tmp_path: Path) -> None:
    contenu = MINIMAL.replace("protocole: SOAP", "protocole: CORBA")
    with pytest.raises(RequeteInvalide) as echec:
        module_catalogue.charger(ecrire(tmp_path, contenu))
    assert "CORBA" in str(echec.value)


def test_champ_obligatoire_manquant(tmp_path: Path) -> None:
    contenu = MINIMAL.replace(
        '        adresse_contrat: "http://127.0.0.1:9001/ws/station.wsdl"\n', "")
    with pytest.raises(RequeteInvalide) as echec:
        module_catalogue.charger(ecrire(tmp_path, contenu))
    assert "adresse_contrat" in str(echec.value)


def test_authentification_incomplete(tmp_path: Path) -> None:
    contenu = MINIMAL.replace("          variable_env: TEST_CLE_ALPHA\n", "")
    with pytest.raises(RequeteInvalide):
        module_catalogue.charger(ecrire(tmp_path, contenu))


def test_aucune_station(tmp_path: Path) -> None:
    with pytest.raises(RequeteInvalide):
        module_catalogue.charger(ecrire(tmp_path, 'version_catalogue: "1"\nstations: []\n'))


# --------------------------------------------------------------------------- #
# Secrets
# --------------------------------------------------------------------------- #
def test_secret_lu_dans_l_environnement(tmp_path: Path, monkeypatch) -> None:
    cat = module_catalogue.charger(ecrire(tmp_path, MINIMAL))
    auth = cat.station("alpha").authentification
    assert auth.cle() == "cle-alpha"               # valeur de développement
    monkeypatch.setenv("TEST_CLE_ALPHA", "secret-de-production")
    assert auth.cle() == "secret-de-production"    # l'environnement l'emporte


def test_secret_absent_sans_defaut(tmp_path: Path) -> None:
    contenu = MINIMAL.replace('          valeur_defaut_dev: "cle-alpha"\n', "")
    cat = module_catalogue.charger(ecrire(tmp_path, contenu))
    with pytest.raises(RequeteInvalide):
        cat.station("alpha").authentification.cle()


def test_resume_ne_divulgue_aucun_secret(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("TEST_CLE_ALPHA", "secret-tres-confidentiel")
    cat = module_catalogue.charger(ecrire(tmp_path, MINIMAL))
    resume = cat.resume()
    assert "secret-tres-confidentiel" not in str(resume)
    assert "cle-alpha" not in str(resume)
    assert resume["stations"][0]["authentification"]["secret_fourni"] is True
    assert resume["annuaire_dynamique"] is False


def test_identite_administration_optionnelle(tmp_path: Path) -> None:
    cat = module_catalogue.charger(ecrire(tmp_path, MINIMAL))
    with pytest.raises(RequeteInvalide):
        cat.station("alpha").authentification_admin()
    reel = module_catalogue.charger(RACINE / "config" / "stations.yaml")
    assert reel.station("gafsa").authentification_admin().cle().startswith("dev-")
