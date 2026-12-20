# -*- coding: utf-8 -*-
"""Injection de pannes réseau devant une vraie station.

Ce module ne simule **aucune réponse métier**. C'est un intermédiaire HTTP
placé entre la plateforme et la station : en fonctionnement normal il relaie
fidèlement la requête et la réponse ; sur commande, il reproduit une panne
de réseau que l'on ne peut pas provoquer autrement sur un poste local :

``NORMAL``
    relais fidèle ;
``COUPURE``
    la connexion est fermée sans réponse — la station est injoignable ;
``LENTEUR``
    la réponse est retardée au-delà du délai d'attente configuré ;
``CORRUPTION``
    la réponse est remplacée par un document illisible — ce que ferait un
    intermédiaire fautif, un portail captif ou une passerelle mal réglée ;
``REPONSE_PERDUE``
    la requête est **réellement exécutée par la station**, puis la connexion
    est coupée avant que la réponse ne revienne. C'est le cas le plus
    intéressant : l'effet a eu lieu, l'appelant l'ignore.

La station derrière reste la vraie station, avec sa vraie base.
"""
from __future__ import annotations

import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Optional

import httpx

NORMAL = "NORMAL"
COUPURE = "COUPURE"
LENTEUR = "LENTEUR"
CORRUPTION = "CORRUPTION"
REPONSE_PERDUE = "REPONSE_PERDUE"

CORPS_CORROMPU = ("<html><body>502 Bad Gateway : ceci n'est pas la réponse "
                  "attendue</body></html>").encode("utf-8")


class _Serveur(ThreadingHTTPServer):
    """Serveur silencieux : couper une connexion n'est pas une anomalie ici."""

    allow_reuse_address = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        return


class ProxyPanne:
    """Intermédiaire HTTP commandable, placé devant une station."""

    def __init__(self, cible: str, hote: str = "127.0.0.1",
                 port: int = 0) -> None:
        self.cible = cible.rstrip("/")
        self.mode = NORMAL
        self.delai_s = 0.0
        self._restant = -1          # nombre d'appels encore affectés (-1 = tous)
        self._apres = 0             # appels normaux avant que la panne commence
        self._chemin = ""           # ne viser que les chemins contenant ceci
        self._methodes: tuple[str, ...] = ()   # ... et ces méthodes
        self.appels: list[dict[str, Any]] = []
        self._verrou = threading.Lock()
        self._serveur = _Serveur((hote, port), self._fabriquer())
        self._serveur.daemon_threads = True
        self._fil: Optional[threading.Thread] = None

    # ------------------------------------------------------------------ #
    @property
    def port(self) -> int:
        return self._serveur.server_address[1]

    @property
    def adresse(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def demarrer(self) -> "ProxyPanne":
        self._fil = threading.Thread(target=self._serveur.serve_forever,
                                     name="proxy-panne", daemon=True)
        self._fil.start()
        return self

    def arreter(self) -> None:
        self._serveur.shutdown()
        self._serveur.server_close()
        if self._fil:
            self._fil.join(timeout=5)

    def regler(self, mode: str, delai_s: float = 0.0,
               nb_appels: int = -1, apres: int = 0,
               chemin: str = "", methodes: tuple[str, ...] = ()) -> None:
        """Programme la panne.

        ``nb_appels`` limite la panne aux n prochains appels concernés
        (``-1`` : tous), ``apres`` laisse passer normalement les n premiers,
        ``chemin`` et ``methodes`` restreignent la panne à certaines
        requêtes. L'ensemble sert à placer la panne précisément dans une
        séquence d'orchestration : perdre la réponse de la réservation sans
        toucher aux lectures qui la précèdent, couper la compensation mais
        pas la réservation, etc.
        """
        with self._verrou:
            self.mode = mode
            self.delai_s = delai_s
            self._restant = nb_appels
            self._apres = apres
            self._chemin = chemin
            self._methodes = tuple(m.upper() for m in methodes)

    def normal(self) -> None:
        self.regler(NORMAL)

    def etat(self, methode: str = "", chemin: str = "") -> tuple[str, float]:
        """Mode applicable à l'appel courant, et décompte des occurrences."""
        with self._verrou:
            if self.mode == NORMAL:
                return NORMAL, 0.0
            if self._chemin and self._chemin not in chemin:
                return NORMAL, 0.0
            if self._methodes and methode.upper() not in self._methodes:
                return NORMAL, 0.0
            if self._apres > 0:
                self._apres -= 1
                return NORMAL, 0.0
            if self._restant == 0:
                self.mode = NORMAL
                return NORMAL, 0.0
            if self._restant > 0:
                self._restant -= 1
            return self.mode, self.delai_s

    def oublier(self) -> None:
        with self._verrou:
            self.appels.clear()

    def nb_appels(self, chemin_contient: str = "") -> int:
        with self._verrou:
            return sum(1 for a in self.appels
                       if chemin_contient in a["chemin"])

    # ------------------------------------------------------------------ #
    def _fabriquer(self):
        proxy = self

        class Relais(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            # Le journal par défaut écrit sur stderr à chaque requête.
            def log_message(self, *_: Any) -> None:  # noqa: N802
                return

            def _traiter(self, methode: str) -> None:
                longueur = int(self.headers.get("Content-Length") or 0)
                corps = self.rfile.read(longueur) if longueur else b""
                mode, delai = proxy.etat(methode, self.path)
                with proxy._verrou:
                    proxy.appels.append({"methode": methode,
                                         "chemin": self.path, "mode": mode})

                if mode == COUPURE:
                    # Rien n'est transmis : la station n'a jamais rien su.
                    self.close_connection = True
                    try:
                        self.connection.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    return

                if mode == LENTEUR:
                    time.sleep(delai)

                if mode == CORRUPTION:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/xml; charset=utf-8")
                    self.send_header("Content-Length", str(len(CORPS_CORROMPU)))
                    self.end_headers()
                    self.wfile.write(CORPS_CORROMPU)
                    return

                reponse = self._relayer(methode, corps)

                if mode == REPONSE_PERDUE:
                    # La station a bien travaillé ; la réponse n'arrive pas.
                    self.close_connection = True
                    try:
                        self.connection.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    return

                self.send_response(reponse.status_code)
                for nom, valeur in reponse.headers.items():
                    if nom.lower() in ("content-length", "transfer-encoding",
                                       "connection"):
                        continue
                    self.send_header(nom, valeur)
                self.send_header("Content-Length", str(len(reponse.content)))
                self.end_headers()
                self.wfile.write(reponse.content)

            def _relayer(self, methode: str, corps: bytes) -> httpx.Response:
                # L'en-tête Host est conservée : la station de Gafsa
                # réécrit l'adresse publiée dans son WSDL d'après elle. La
                # retirer ferait pointer le contrat vers la station elle-même
                # et le client SOAP contournerait l'intermédiaire.
                entetes = {nom: valeur for nom, valeur in self.headers.items()
                           if nom.lower() not in ("content-length",
                                                  "connection")}
                return httpx.request(methode, proxy.cible + self.path,
                                     content=corps or None, headers=entetes,
                                     timeout=30.0)

            def do_GET(self) -> None:      # noqa: N802
                self._traiter("GET")

            def do_POST(self) -> None:     # noqa: N802
                self._traiter("POST")

            def do_PUT(self) -> None:      # noqa: N802
                self._traiter("PUT")

            def do_PATCH(self) -> None:    # noqa: N802
                self._traiter("PATCH")

            def do_DELETE(self) -> None:   # noqa: N802
                self._traiter("DELETE")

        return Relais


def port_libre() -> int:
    """Un port TCP libre, aussitôt refermé : rien n'écoutera dessus."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as prise:
        prise.bind(("127.0.0.1", 0))
        return prise.getsockname()[1]
