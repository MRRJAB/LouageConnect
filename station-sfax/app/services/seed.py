# -*- coding: utf-8 -*-
"""Données initiales de la station de Sfax.

Les données sont fictives mais cohérentes : référentiel réaliste, puis
historique de fréquentation reconstitué jour par jour. L'historique est
généré par accumulation réelle des arrivées (un départ a lieu quand le
véhicule est rempli), ce qui rend les durées de remplissage cohérentes avec
les taux d'arrivée : l'estimation statistique s'appuie donc sur des données
homogènes. La graine aléatoire est fixe : la génération est reproductible.
"""
from __future__ import annotations

import random
from datetime import timedelta

from app.core import clock
from app.core.config import parametres
from app.core.db import connexion, transaction
from app.core.security import hacher_mot_de_passe
from app.services import louage_service

CHAUFFEURS = [
    ("Mohamed Trabelsi", "+216 98 112 334", "SFX-P-10021"),
    ("Hichem Jaziri", "+216 97 445 221", "SFX-P-10022"),
    ("Nabil Chaabane", "+216 95 778 310", "SFX-P-10023"),
    ("Sami Kammoun", "+216 92 334 907", "SFX-P-10024"),
    ("Youssef Mabrouk", "+216 94 220 118", "SFX-P-10025"),
    ("Karim Bouzid", "+216 99 561 402", "SFX-P-10026"),
    ("Anis Derbel", "+216 96 884 773", "SFX-P-10027"),
    ("Tarek Guesmi", "+216 93 017 655", "SFX-P-10028"),
]

VEHICULES = [
    ("161 TU 4512", "Mercedes Vito", 8),
    ("161 TU 7734", "Mercedes Vito", 8),
    ("162 TU 1180", "Toyota Hiace", 8),
    ("162 TU 3391", "Toyota Hiace", 8),
    ("163 TU 6042", "Renault Trafic", 8),
    ("163 TU 8855", "Renault Trafic", 8),
    ("164 TU 2277", "Mercedes Vito", 8),
    ("164 TU 9134", "Toyota Hiace", 8),
    ("165 TU 5508", "Fiat Ducato", 8),
    ("165 TU 7621", "Mercedes Vito", 8),
]

# ville, distance_km, duree_minutes, tarif_dt, taux d'arrivée de référence (voyageurs/heure)
DESTINATIONS = [
    ("Gabès", 140.0, 120, 12.0, 6.0),
    ("Tunis", 270.0, 210, 22.0, 7.0),
    ("Sousse", 130.0, 100, 11.0, 5.0),
    ("Mahdia", 60.0, 55, 6.0, 4.0),
    ("Kairouan", 145.0, 120, 12.5, 3.0),
]

# Profil de fréquentation horaire (heures creuses / heures de pointe)
PROFIL_HORAIRE = {
    6: 0.6, 7: 1.4, 8: 1.5, 9: 1.1, 10: 0.8, 11: 0.8, 12: 0.7,
    13: 0.8, 14: 0.9, 15: 1.0, 16: 1.3, 17: 1.4, 18: 1.0, 19: 0.6, 20: 0.3,
}

JOURS_HISTORIQUE = 14
GRAINE = 20260401


def donnees_presentes() -> bool:
    ligne = connexion().execute("SELECT COUNT(*) AS n FROM destinations").fetchone()
    return int(ligne["n"]) > 0


def initialiser(forcer: bool = False) -> dict:
    """Crée le référentiel, l'historique et la file d'attente initiale."""
    if donnees_presentes() and not forcer:
        return {"statut": "deja_initialisee"}

    aleatoire = random.Random(GRAINE)
    with transaction() as conn:
        # --- référentiel ---------------------------------------------------
        for nom, telephone, permis in CHAUFFEURS:
            conn.execute(
                "INSERT OR IGNORE INTO chauffeurs (nom, telephone, numero_permis) "
                "VALUES (?,?,?)",
                (nom, telephone, permis),
            )
        ids_chauffeurs = [
            int(l["id"]) for l in conn.execute("SELECT id FROM chauffeurs ORDER BY id")
        ]
        for index, (immat, modele, capacite) in enumerate(VEHICULES):
            conn.execute(
                "INSERT OR IGNORE INTO vehicules (immatriculation, modele, capacite, "
                "chauffeur_id) VALUES (?,?,?,?)",
                (immat, modele, capacite, ids_chauffeurs[index % len(ids_chauffeurs)]),
            )
        for ville, distance, duree, tarif, _ in DESTINATIONS:
            conn.execute(
                "INSERT OR IGNORE INTO destinations (ville, distance_km, duree_minutes, "
                "tarif_dt) VALUES (?,?,?,?)",
                (ville, distance, duree, tarif),
            )

        # --- utilisateurs ---------------------------------------------------
        conn.execute(
            "INSERT OR IGNORE INTO utilisateurs (identifiant, mot_de_passe_hash, "
            "nom_complet, role) VALUES (?,?,?,?)",
            ("agent.sfax", hacher_mot_de_passe(parametres.mot_de_passe_agent_initial),
             "Agent de la station de Sfax", "AGENT_SFAX"),
        )
        conn.execute(
            "INSERT OR IGNORE INTO utilisateurs (identifiant, mot_de_passe_hash, "
            "nom_complet, role) VALUES (?,?,?,?)",
            ("admin.sfax", hacher_mot_de_passe(parametres.cle_admin),
             "Administrateur technique", "ADMIN_TECHNIQUE"),
        )

        # --- historique de fréquentation ------------------------------------
        destinations = {
            l["ville"]: l
            for l in conn.execute("SELECT * FROM destinations").fetchall()
        }
        vehicules = conn.execute("SELECT * FROM vehicules ORDER BY id").fetchall()
        aujourdhui = clock.maintenant().replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        nb_arrivees = nb_departs = 0

        for ville, _, duree, _, taux_reference in DESTINATIONS:
            destination = destinations[ville]
            capacite = 8
            for jour in range(JOURS_HISTORIQUE, 0, -1):
                date = aujourdhui - timedelta(days=jour)
                accumulateur = 0
                debut_remplissage = date + timedelta(hours=6)
                for heure, facteur in PROFIL_HORAIRE.items():
                    attendu = taux_reference * facteur
                    nombre = max(0, int(round(aleatoire.gauss(attendu, attendu * 0.35))))
                    minutes = sorted(aleatoire.sample(range(60), min(nombre, 60)))
                    for minute in minutes:
                        moment = date + timedelta(hours=heure, minutes=minute)
                        conn.execute(
                            """
                            INSERT INTO arrivees_voyageurs
                                (destination_id, nb_places, arrive_le, jour_semaine,
                                 creneau_heure, origine)
                            VALUES (?,1,?,?,?,'HISTORIQUE_INITIAL')
                            """,
                            (int(destination["id"]), clock.iso(moment),
                             moment.weekday(), moment.hour),
                        )
                        nb_arrivees += 1
                        accumulateur += 1
                        if accumulateur >= capacite:
                            accumulateur -= capacite
                            vehicule = vehicules[aleatoire.randrange(len(vehicules))]
                            duree_remplissage = round(
                                (moment - debut_remplissage).total_seconds() / 60.0, 2
                            )
                            conn.execute(
                                """
                                INSERT INTO historique_departs
                                    (destination_id, vehicule_id, louage_id, depart_le,
                                     arrivee_le, duree_remplissage_minutes, nb_passagers,
                                     capacite, jour_semaine, creneau_heure, origine)
                                VALUES (?,?,NULL,?,?,?,?,?,?,?,'HISTORIQUE_INITIAL')
                                """,
                                (int(destination["id"]), int(vehicule["id"]),
                                 clock.iso(moment),
                                 clock.iso(moment + timedelta(minutes=duree)),
                                 max(duree_remplissage, 1.0), capacite, capacite,
                                 moment.weekday(), moment.hour),
                            )
                            nb_departs += 1
                            debut_remplissage = moment

    # --- file d'attente initiale (hors transaction : passe par le service) --
    vehicules = [dict(l) for l in connexion().execute(
        "SELECT * FROM vehicules ORDER BY id").fetchall()]
    destinations = [dict(l) for l in connexion().execute(
        "SELECT * FROM destinations ORDER BY id").fetchall()]
    louages_crees = []
    for index, vehicule in enumerate(vehicules):
        destination = destinations[index % len(destinations)]
        try:
            louages_crees.append(
                louage_service.creer_louage(int(vehicule["id"]), int(destination["id"]))
            )
        except Exception:  # noqa: BLE001 - un véhicule déjà en file est ignoré
            continue

    # Quelques voyageurs physiques déjà présents, pour un état initial réaliste.
    presences = {"Gabès": 3, "Tunis": 2, "Sousse": 1, "Mahdia": 0, "Kairouan": 2}
    noms = ["Amine B.", "Salwa K.", "Rami T.", "Ines M.", "Hatem Z.", "Olfa S."]
    for louage in louages_crees:
        if louage["etat"] != "EN_REMPLISSAGE":
            continue
        for i in range(presences.get(louage["destination"], 0)):
            louage_service.enregistrer_passager_physique(
                louage["id"], noms[i % len(noms)], 1
            )

    return {
        "statut": "initialisee",
        "chauffeurs": len(CHAUFFEURS),
        "vehicules": len(VEHICULES),
        "destinations": len(DESTINATIONS),
        "arrivees_historiques": nb_arrivees,
        "departs_historiques": nb_departs,
        "louages_en_file": len(louages_crees),
    }
