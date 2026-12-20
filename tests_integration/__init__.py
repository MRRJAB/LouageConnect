# -*- coding: utf-8 -*-
"""Tests d'intégration de LouageConnect, exécutés contre les services réels.

Ces tests ne remplacent aucun service par un objet fictif : ils appellent le
service SOAP de Gafsa, le service REST de Sfax et l'API de la plateforme tels
qu'ils tournent sur le poste. Un service arrêté fait **échouer** la suite au
lieu de la faire passer silencieusement.

Les seules pièces simulées se trouvent dans :mod:`tests_integration.pannes`,
et ce sont des *pannes de réseau* placées devant une vraie station : un
intermédiaire qui coupe la connexion, retarde la réponse ou renvoie un
document illisible. Aucune réponse métier n'y est fabriquée ; la station
derrière reste la vraie.
"""

VERSION = "1.0.0"
