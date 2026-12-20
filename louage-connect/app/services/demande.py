# -*- coding: utf-8 -*-
"""Analyse de la demande de transport.

La plateforme occupe une position que les stations n'ont pas : elle voit ce
que les voyageurs **cherchent**, et pas seulement ce qu'ils ont obtenu. Deux
informations y sont donc conservées :

* chaque recherche d'itinéraire, satisfaite ou non ;
* chaque intention non satisfaite, avec son motif (aucune offre, complet,
  attente trop longue, abandon).

Les indicateurs produits sont de simples agrégats comptés et des moyennes :
aucune prédiction, aucun modèle appris. Quand les observations sont trop
peu nombreuses pour conclure, c'est dit explicitement.
"""
from __future__ import annotations

from typing import Any, Optional

from app.core import clock, db

#: Motifs d'intention non satisfaite.
MOTIFS = ("AUCUNE_OFFRE", "TROP_DE_CORRESPONDANCES", "COMPLET",
          "ATTENTE_TROP_LONGUE", "ABANDON", "ECHEC_RESERVATION")

#: En dessous de ce nombre d'observations, aucun classement n'est présenté
#: comme significatif.
SEUIL_SIGNIFICATIF = 5


# --------------------------------------------------------------------------- #
# Enregistrement
# --------------------------------------------------------------------------- #
def enregistrer_recherche(resultat: dict[str, Any]) -> None:
    """Consigne une recherche d'itinéraire et son issue."""
    recherche = resultat["recherche"]
    diagnostic = resultat["diagnostic"]
    maintenant = clock.maintenant()
    db.ecrire(
        """
        INSERT INTO recherches
            (correlation_id, ville_depart, ville_arrivee, nb_places,
             nb_itineraires, nb_directs, nb_composes, satisfaite, duree_ms,
             jour_semaine, creneau_heure, horodatage)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (recherche.get("correlation_id"), recherche["ville_depart"],
         recherche["ville_arrivee"], recherche["nb_places"],
         resultat["nb_itineraires"], resultat["nb_directs"],
         resultat["nb_composes"], 1 if diagnostic["satisfaite"] else 0,
         recherche.get("duree_ms"), clock.jour_semaine(maintenant),
         clock.creneau_horaire(maintenant), recherche["horodatage"]),
    )
    if not diagnostic["satisfaite"]:
        enregistrer_intention(
            recherche["ville_depart"], recherche["ville_arrivee"],
            recherche["nb_places"], diagnostic.get("motif", "AUCUNE_OFFRE"),
            details={"message": diagnostic.get("message"),
                     "chemins_examines": diagnostic.get("chemins_examines")},
            correlation_id=recherche.get("correlation_id"))


def enregistrer_intention(ville_depart: str, ville_arrivee: str,
                          nb_places: int, motif: str,
                          details: Optional[dict[str, Any]] = None,
                          correlation_id: Optional[str] = None,
                          date_souhaitee: Optional[str] = None,
                          creneau_souhaite: Optional[int] = None) -> None:
    """Consigne une demande que la plateforme n'a pas pu satisfaire.

    ``date_souhaitee`` et ``creneau_souhaite`` sont ceux que le voyageur
    annonce pour son déplacement ; ils n'ont pas de raison de coïncider avec
    l'instant de la déclaration, qui est enregistré à part. Une intention
    sans date reste valable : elle ne compte alors que dans les totaux par
    liaison.
    """
    import json

    maintenant = clock.maintenant()
    db.ecrire(
        """
        INSERT INTO intentions
            (ville_depart, ville_arrivee, nb_places, motif, details_json,
             correlation_id, jour_semaine, creneau_heure, date_souhaitee,
             creneau_souhaite, horodatage)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)
        """,
        (ville_depart, ville_arrivee, nb_places,
         motif if motif in MOTIFS else "AUCUNE_OFFRE",
         json.dumps(details or {}, ensure_ascii=False), correlation_id,
         clock.jour_semaine(maintenant), clock.creneau_horaire(maintenant),
         date_souhaitee, creneau_souhaite,
         clock.iso(maintenant)),
    )


# --------------------------------------------------------------------------- #
# Indicateurs
# --------------------------------------------------------------------------- #
def statistiques(limite_paires: int = 15) -> dict[str, Any]:
    """Synthèse de la demande observée, avec son niveau de significativité."""
    total = db.lire_un("SELECT COUNT(*) AS n FROM recherches")
    nb_recherches = int(total["n"]) if total else 0
    if nb_recherches == 0:
        return {
            "recherches": 0,
            "message": ("Aucune recherche enregistrée : les indicateurs de "
                        "demande seront disponibles dès les premières "
                        "recherches de voyageurs."),
        }

    satisfaites = db.lire_un(
        "SELECT COUNT(*) AS n FROM recherches WHERE satisfaite = 1")
    nb_satisfaites = int(satisfaites["n"]) if satisfaites else 0

    paires = db.lire_tous(
        """
        SELECT ville_depart, ville_arrivee,
               COUNT(*)                AS recherches,
               SUM(satisfaite)         AS satisfaites,
               SUM(nb_places)          AS places_demandees,
               AVG(duree_ms)           AS duree_moyenne_ms
        FROM recherches
        GROUP BY ville_depart, ville_arrivee
        ORDER BY recherches DESC, ville_depart
        LIMIT ?
        """, (limite_paires,))

    creneaux = db.lire_tous(
        """
        SELECT creneau_heure, COUNT(*) AS recherches, SUM(satisfaite) AS satisfaites
        FROM recherches GROUP BY creneau_heure ORDER BY creneau_heure
        """)

    jours = db.lire_tous(
        """
        SELECT jour_semaine, COUNT(*) AS recherches, SUM(satisfaite) AS satisfaites
        FROM recherches GROUP BY jour_semaine ORDER BY jour_semaine
        """)

    motifs = db.lire_tous(
        """
        SELECT motif, COUNT(*) AS nombre FROM intentions
        GROUP BY motif ORDER BY nombre DESC
        """)

    non_satisfaites = db.lire_tous(
        """
        SELECT ville_depart, ville_arrivee, COUNT(*) AS nombre,
               SUM(nb_places) AS places
        FROM intentions
        GROUP BY ville_depart, ville_arrivee
        ORDER BY nombre DESC, ville_depart
        LIMIT ?
        """, (limite_paires,))

    return {
        "recherches": nb_recherches,
        "satisfaites": nb_satisfaites,
        "non_satisfaites": nb_recherches - nb_satisfaites,
        "taux_satisfaction": round(nb_satisfaites / nb_recherches, 4),
        "significatif": nb_recherches >= SEUIL_SIGNIFICATIF,
        "seuil_significatif": SEUIL_SIGNIFICATIF,
        "methode": ("Comptage direct des recherches enregistrées et des "
                    "intentions non satisfaites ; aucune extrapolation."),
        "liaisons_recherchees": [
            {
                "ville_depart": p["ville_depart"],
                "ville_arrivee": p["ville_arrivee"],
                "recherches": int(p["recherches"]),
                "satisfaites": int(p["satisfaites"] or 0),
                "places_demandees": int(p["places_demandees"] or 0),
                "taux_satisfaction": round(
                    (p["satisfaites"] or 0) / int(p["recherches"]), 4),
                "duree_moyenne_ms": (round(float(p["duree_moyenne_ms"]), 2)
                                     if p["duree_moyenne_ms"] is not None else None),
            }
            for p in paires
        ],
        "demande_non_satisfaite": [
            {
                "ville_depart": p["ville_depart"],
                "ville_arrivee": p["ville_arrivee"],
                "intentions": int(p["nombre"]),
                "places": int(p["places"] or 0),
            }
            for p in non_satisfaites
        ],
        "motifs": {m["motif"]: int(m["nombre"]) for m in motifs},
        "par_creneau_horaire": [
            {"heure": int(c["creneau_heure"]), "recherches": int(c["recherches"]),
             "satisfaites": int(c["satisfaites"] or 0)}
            for c in creneaux
        ],
        "par_jour_semaine": [
            {"jour": int(j["jour_semaine"]), "recherches": int(j["recherches"]),
             "satisfaites": int(j["satisfaites"] or 0)}
            for j in jours
        ],
    }


def liaisons_a_renforcer(minimum_intentions: int = 3) -> dict[str, Any]:
    """Liaisons où la demande observée dépasse l'offre, du point de vue des faits.

    Il s'agit d'un constat, pas d'une prévision : on compte les intentions
    non satisfaites par liaison et on les rapporte au nombre de recherches.
    Une liaison n'est signalée que si le nombre d'observations atteint le
    minimum demandé.
    """
    lignes = db.lire_tous(
        """
        SELECT i.ville_depart, i.ville_arrivee,
               COUNT(*)        AS intentions,
               SUM(i.nb_places) AS places,
               (SELECT COUNT(*) FROM recherches r
                 WHERE r.ville_depart = i.ville_depart
                   AND r.ville_arrivee = i.ville_arrivee) AS recherches
        FROM intentions i
        GROUP BY i.ville_depart, i.ville_arrivee
        HAVING intentions >= ?
        ORDER BY intentions DESC
        """, (minimum_intentions,))
    return {
        "minimum_intentions": minimum_intentions,
        "methode": ("Comptage des intentions non satisfaites par liaison, "
                    "rapporté au nombre de recherches sur la même liaison."),
        "liaisons": [
            {
                "ville_depart": l["ville_depart"],
                "ville_arrivee": l["ville_arrivee"],
                "intentions_non_satisfaites": int(l["intentions"]),
                "places_demandees": int(l["places"] or 0),
                "recherches": int(l["recherches"] or 0),
                "part_non_satisfaite": (
                    round(int(l["intentions"]) / int(l["recherches"]), 4)
                    if l["recherches"] else None),
            }
            for l in lignes
        ],
    }


# --------------------------------------------------------------------------- #
# Planification à partir des intentions datées
# --------------------------------------------------------------------------- #
def planification(capacite_vehicule: int, ville_depart: Optional[str] = None,
                  minimum_places: int = 1) -> dict[str, Any]:
    """Besoin en véhicules déduit des intentions, par liaison et par créneau.

    Règle déterministe et vérifiable : pour chaque (liaison, date, créneau),
    le nombre de véhicules suggéré est le nombre de places demandées divisé
    par la capacité d'un véhicule, arrondi au supérieur. Rien n'est prédit :
    on ne compte que des intentions déjà déclarées.

    La capacité n'est pas devinée par la plateforme : elle est fournie par
    l'appelant, qui la lit chez sa station. C'est elle qui connaît ses
    véhicules, et la réponse rappelle la valeur utilisée.

    La suggestion reste soumise à la décision de l'agent : une intention
    n'est ni une réservation ni une présence.
    """
    import math

    conditions = ["date_souhaitee IS NOT NULL"]
    parametres: list[Any] = []
    if ville_depart:
        conditions.append("ville_depart = ?")
        parametres.append(ville_depart)
    parametres.append(minimum_places)

    lignes = db.lire_tous(
        f"""
        SELECT ville_depart, ville_arrivee, date_souhaitee, creneau_souhaite,
               COUNT(*)       AS intentions,
               SUM(nb_places) AS places
        FROM intentions
        WHERE {' AND '.join(conditions)}
        GROUP BY ville_depart, ville_arrivee, date_souhaitee, creneau_souhaite
        HAVING places >= ?
        ORDER BY date_souhaitee, creneau_souhaite, places DESC
        """, tuple(parametres))

    creneaux = []
    for ligne in lignes:
        places = int(ligne["places"] or 0)
        creneaux.append({
            "ville_depart": ligne["ville_depart"],
            "ville_arrivee": ligne["ville_arrivee"],
            "date_souhaitee": ligne["date_souhaitee"],
            "creneau_souhaite": (int(ligne["creneau_souhaite"])
                                 if ligne["creneau_souhaite"] is not None else None),
            "voyageurs_interesses": int(ligne["intentions"]),
            "places_demandees": places,
            "vehicules_suggeres": math.ceil(places / capacite_vehicule),
        })

    sans_date = db.lire_un(
        "SELECT COUNT(*) AS n FROM intentions WHERE date_souhaitee IS NULL")
    return {
        "horodatage": clock.iso(),
        "capacite_vehicule_utilisee": capacite_vehicule,
        "ville_depart": ville_depart,
        "minimum_places": minimum_places,
        "methode": ("Places demandées par (liaison, date, créneau), divisées "
                    "par la capacité d'un véhicule, arrondies au supérieur. "
                    "Comptage d'intentions déjà déclarées, sans prévision."),
        "avertissement": ("Une intention n'est ni une réservation ni une "
                          "présence : la suggestion est soumise à la "
                          "décision de l'agent."),
        "intentions_sans_date": int(sans_date["n"]) if sans_date else 0,
        "creneaux": creneaux,
    }
