# État d'avancement — LouageConnect

Dernière mise à jour : **6 décembre 2026**.

Ce fichier sert à reprendre le travail après une interruption : il dit ce qui
est fait et **vérifié**, ce qui reste, et comment remettre le poste en état de
marche en trois commandes.

---

## 1. Reprendre en trois commandes

```powershell
powershell -ExecutionPolicy Bypass -File scripts\installer.ps1 -Verifier
```

```powershell
powershell -ExecutionPolicy Bypass -File scripts\demarrer-tout.ps1
```

```powershell
powershell -ExecutionPolicy Bypass -File scripts\etat.ps1
```

`etat.ps1` doit afficher les quatre services en « OK », une horloge en mode
`REEL` et « Intégration complète : 2/2 stations joignables ». Si une horloge
est restée en mode `SIMULE`, une simulation s'est interrompue : relancer
`scripts\simuler.ps1`, qui remet l'heure réelle en terminant, ou appeler
`POST /admin/horloge` avec `{"mode": "REEL"}`.

Pour tout vérifier d'un coup :

```powershell
powershell -ExecutionPolicy Bypass -File scripts\tester-tout.ps1
```

---

## 2. Ce qui est terminé et vérifié

| # | Étape | État | Preuve |
|---|---|---|---|
| 1 | Poste de travail : JDK et Maven **portables** dans `tools/`, environnements virtuels Python par application, paquets npm | terminé | `installer.ps1 -Verifier` |
| 2 | Station de Gafsa — contrat d'abord : XSD avec facettes réelles, WSDL engendré, **une seule liaison SOAP 1.1** | terminé | `http://127.0.0.1:8081/ws/station.wsdl` |
| 3 | Station de Gafsa — métier complet, SQLite, SOAP Header d'authentification, SOAP Fault structuré, façade JSON privée `/agent/**` | terminé | 26 tests JUnit |
| 4 | Station de Sfax — REST/OpenAPI, `Idempotency-Key`, erreurs normalisées, SQLite, métier identique | terminé | 46 tests pytest |
| 5 | Catalogue de stations partenaires en fichier (`stations.yaml`), **aucun annuaire dynamique, aucun UDDI** | terminé | `/sante` → `annuaire_dynamique: false` |
| 6 | Plateforme — adaptateurs SOAP (Zeep) et REST (HTTPX) vers un modèle pivot commun | terminé | 77 tests pytest + tests d'intégration |
| 7 | Plateforme — graphe des liaisons construit depuis les stations, recherche directe et avec une correspondance | terminé | `/reseau`, `/supervision/graphe` |
| 8 | Plateforme — orchestration **Saga** avec compensation, idempotence, disjoncteur, classement des causes d'échec, mode dégradé | terminé | `test_saga.py`, `test_fiabilite.py` |
| 9 | Événements (webhooks au moins une fois, dédoublonnage) et temps réel (WebSocket, rattrapage sans trou) | terminé | `test_evenements.py` |
| 10 | Interface React, quatre espaces : voyageur, agent Gafsa, agent Sfax, tableau de bord technique | terminé | <http://127.0.0.1:5173/> |
| 11 | Simulateur de trafic (profils, mode manuel, vitesse, concurrence, panne réelle d'une station) et expérience comparative A/B à plusieurs graines, résultats en CSV et JSON | terminé | `simulateur/resultats/` |
| 12 | Suites de tests : contrats, SOAP, REST, intégration, métier, concurrence, événements, pannes injectées, cloisonnement des identités entre stations | terminé | 142 tests d'intégration |
| 13 | Automatisation PowerShell, README technique (installation, démarrage, tests, réinitialisation), ce fichier | terminé | `scripts/` |
| 14 | Vérification des quatre interfaces sur la pile démarrée, et scénario de panne réelle en 18 constats | terminé | `scripts\scenario-panne.ps1` |

### Dernière exécution complète des tests

| Suite | Résultat | Durée |
|---|---|---|
| Station de Gafsa (JUnit) | **26 passés** | 16 s |
| Station de Sfax (pytest) | **46 passés** | 7 s |
| Plateforme (pytest) | **77 passés** | 2 s |
| Intégration, suite entière (pytest) | **139 passés** | 235 s |
| Intégration, cloisonnement des identités (3 tests ajoutés le 6 décembre) | **3 passés** | 3 s |

La campagne complète des quatre suites a eu lieu le 6 décembre 2026 sur la
pile démarrée par `scripts\demarrer-tout.ps1` : 288 tests, aucun échec. Les
trois tests de cloisonnement ont été ajoutés après cette campagne et passent
sur la même pile ; la suite d'intégration en compte donc 142.

### Scénario de panne réelle

`scripts\scenario-panne.ps1` arrête réellement le processus de la station de
Sfax, puis le relance. Dernière exécution le 6 décembre 2026 : **18 constats
sur 18**. La plateforme détecte l'indisponibilité, les recherches qui ne
dépendent pas de Sfax continuent, une réservation qui l'exige est refusée
franchement sans place laissée bloquée, le disjoncteur s'ouvre puis se
referme, et le retour de la station rend les itinéraires composés de nouveau
réservables.

### Expérience comparative A/B

Dernière exécution le 6 décembre 2026, 4 voyageurs par scénario sur les
graines 20261205 et 20261206. Les indicateurs du §21 sont produits à partir
des réponses réelles des services : composition d'itinéraire mesurée à
66,5 ms en moyenne, orchestration Saga à 51 ms, temps de réponse moyen de
6,9 ms en REST et 11,1 ms en SOAP, aucun échec d'appel, aucune double
réservation dans les deux bras. Les résultats sont dans
`simulateur/resultats/`.

---

## 3. Défauts trouvés et corrigés en cours de route

Ils sont notés ici parce qu'ils expliquent la forme actuelle du code, et
parce que chacun est désormais gardé par un test.

1. **Jetons datés sur l'horloge simulée.** La plateforme et la station de
   Sfax signaient leurs jetons avec l'horloge *simulée*, alors que la
   bibliothèque JWT les vérifie avec l'horloge *système* : dès que la
   simulation avançait l'heure, un quart des réservations en ligne était
   refusé (« émis dans le futur »). Les jetons sont maintenant datés sur
   l'horloge réelle ; les délais métier, eux, suivent toujours l'horloge
   simulée. Deux tests de non-régression gardent la distinction
   (`test_securite.py` dans les deux projets).
2. **HTTP 500 sur un jeton valide d'un compte supprimé.** La signature était
   bonne, le compte n'existait plus, et l'insertion échouait sur une clé
   étrangère. L'existence du compte est maintenant contrôlée à
   l'authentification.
3. **Erreurs inattendues sans en-têtes CORS.** Une erreur 500 arrivait dans
   le navigateur comme « service injoignable », ce qui masquait la vraie
   cause. Un intercepteur placé **à l'intérieur** de la couche CORS renvoie
   désormais une erreur JSON correcte, avec l'identifiant de corrélation.
4. **`POST /reservations` répondait 201 en cas de rejeu et d'échec**, en
   contradiction avec son propre OpenAPI. Il répond maintenant 200 au rejeu,
   201 à la création, 409 à l'échec.
5. **`compensation_etat: null`** dans les réponses : l'absence de
   compensation est désormais explicite (`NON_REQUISE`).
6. **Départs jamais forcés dans le simulateur** : il devinait le seuil
   d'occupation minimale. Il lit maintenant les règles publiées par chaque
   station.
7. **Commentaires devenus faux** sur une prétendue double liaison SOAP
   1.1/1.2 du WSDL (dans `stations.yaml` et dans l'adaptateur SOAP) :
   corrigés, la station ne publie qu'une liaison SOAP 1.1.
8. **Quatre interfaces vérifiées sur la pile démarrée, le 6 décembre 2026,
   et neuf défauts réels corrigés.** Quatre d'entre eux étaient des noms de
   champs divergents entre l'interface et le service, que seule une
   vérification en marche pouvait révéler : « Derniers départs » appelait
   `/departs` (l'ordre de la file en cours) au lieu de `/historique` ; les
   indicateurs de fréquentation lisaient des clés de premier niveau alors
   que le service les imbrique sous `total` ; le tableau des taux d'arrivée
   attendait `passagers_par_heure` et `qualite`, qui n'existent pas ; la
   colonne ÉCHANGE du tableau de bord lisait `requete`/`reponse` au lieu de
   `requete_brute`/`reponse_brute`, les étapes Saga `segment` et
   `termine_le` au lieu de `requete.segment` et `maj_le`, et les trois
   tableaux de la demande des champs tous différents de ceux publiés.
   Le cinquième était plus grave : **passer de l'espace agent de Gafsa à
   celui de Sfax réutilisait la session et les données de Gafsa**, avec un
   bandeau 401 par-dessus. La route changeait mais le composant restait
   monté ; une clé de remontage dans `App.jsx` et une réinitialisation de
   session sur changement de clé dans `hooks.js` l'ont corrigé. Enfin, le
   check-in était proposé sur des voyages qui ne détenaient plus de place.
9. **Assertion fausse dans la suite d'intégration** : `test_evenements.py`
   lisait un champ `envoyes` qu'aucune station ne publie (`KeyError`). Le
   test vérifie maintenant ce qui compte : que la file sortante de la
   station se vide.
10. **Faux positif du contrôle de double réservation** dans l'expérience
   A/B : les deux stations numérotent leurs passagers chacune de son côté,
   et deux identifiants égaux passaient pour une même place attribuée deux
   fois. Les références portent maintenant le préfixe de leur station.
11. **Dossiers d'échafaudage anglais vides** (`docs/`, `experiments/`,
   `frontend/`, `simulator/`, `tests/` à la racine, et sept sous-dossiers de
   `louage-connect/app/`) : supprimés le 5 décembre 2026, après vérification
   qu'ils ne contenaient aucun fichier et qu'aucun script, import ou fichier
   de configuration ne les référençait.

---

## 4. Points d'attention pour la suite

* **Ne jamais remplacer un appel de service Web par une valeur en dur.** Si
  une donnée manque, c'est qu'une opération manque au contrat de la station.
  Le relais de pannes de `tests_integration/pannes.py` ne fabrique que des
  défaillances *réseau* ; il ne fabrique aucune réponse métier.
* **Les règles métier appartiennent aux stations.** Tout client — plateforme,
  simulateur, test — doit les lire chez elles.
* **La plateforme n'ouvre pas `gafsa.db` ni `sfax.db`.** Un test
  d'intégration qui en aurait besoin est un test mal écrit.
* **Services limités à `127.0.0.1`.** Changer l'adresse d'écoute exposerait
  les services au réseau local.
* **Secrets en variables d'environnement.** `scripts\secrets.ps1` est le
  seul endroit où écrire des valeurs réelles, et il ne se partage pas.

### Travaux possibles, non engagés

* Une troisième station partenaire : une entrée dans `stations.yaml`, et un
  adaptateur si son protocole diffère des deux existants.
* Recherche à deux correspondances (`correspondances_max` est un paramètre).
* **`CorrespondanceModifiee`**, cité au §15 du cahier des charges parmi les
  « événements possibles », n'est pas implémenté : aucun événement n'avertit
  aujourd'hui qu'une correspondance déjà engagée a changé. Les douze autres
  types le sont, `StationIndisponible` compris (la plateforme le dérive de
  `LOUAGE_INDISPONIBLE` et le diffuse comme notification). Ce serait une
  fonctionnalité nouvelle, pas une correction.
* **Tests automatisés des interfaces.** Le §22 demande de vérifier les
  parcours utilisateurs ; ils l'ont été **en marche**, dans un navigateur,
  sur les quatre espaces, ce qui a révélé les neuf défauts du §3 ci-dessus.
  Il n'y a pas pour autant de suite automatisée côté React : `louage-web`
  n'embarque ni Vitest ni Playwright, et en ajouter une installerait de
  nouvelles dépendances.

---

## 5. Où se trouve quoi

| Je cherche… | C'est ici |
|---|---|
| le contrat SOAP | `station-gafsa/src/main/resources/xsd/station.xsd` |
| la liste des stations partenaires | `louage-connect/config/stations.yaml` |
| la traduction SOAP/REST → modèle pivot | `louage-connect/app/adaptateurs/` |
| l'orchestration et la compensation | `louage-connect/app/services/saga.py` |
| le graphe et la recherche d'itinéraires | `louage-connect/app/services/graphe.py`, `recherche.py` |
| les quatre espaces de l'interface | `louage-web/src/espaces/` |
| les tests contre les services démarrés | `tests_integration/` |
| l'injection de pannes réseau | `tests_integration/pannes.py` |
| le simulateur et l'expérience A/B | `simulateur/` |
| les journaux des processus démarrés | `journaux/` |
| les bases de données | `data/` |
| le scénario de panne réelle | `scripts/scenario-panne.ps1` |
| les commandes de réinitialisation | `README.md`, §4 |
