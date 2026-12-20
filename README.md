# LouageConnect

Plateforme d'intégration de stations de louage tunisiennes, construite comme
une architecture orientée services : deux stations **réellement autonomes**
publient chacune son contrat — l'une en SOAP, l'autre en REST — et une
plateforme les compose sans jamais toucher à leurs bases de données.

Tout tourne en local sur un seul poste Windows, sans machine virtuelle, sans
conteneur, et avec des outils gratuits uniquement.

---

## 1. Les quatre applications

| Application | Technologie | Rôle | Port | Contrat publié |
|---|---|---|---|---|
| `station-gafsa` | Java 21, Spring Boot 3.4.1, Spring WS, SQLite | Station autonome **fournisseur SOAP** (24 opérations) | 8081 | `/ws/station.wsdl`, `/ws/station-gafsa.xsd` |
| `station-sfax` | Python 3.11, FastAPI, SQLite | Station autonome **fournisseur REST** (38 chemins) | 8082 | `/openapi.json`, `/docs` |
| `louage-connect` | Python 3.11, FastAPI, Zeep, HTTPX, SQLite | **Consommateur** SOAP + REST et **fournisseur** REST (51 chemins) | 8000 | `/openapi.json`, `/docs` |
| `louage-web` | React 18, Vite | Interface en quatre espaces | 5173 | — |

Chaque application a sa propre base SQLite dans `data/`
(`gafsa.db`, `sfax.db`, `louageconnect.db`). **La plateforme n'ouvre jamais
`gafsa.db` ni `sfax.db`** : elle ne connaît des stations que ce que leurs
services Web publient. C'est vérifié par les tests d'intégration, qui ne
lisent eux non plus aucune base de station.

```
   Navigateur (5173)
         │  REST + WebSocket
         ▼
   ┌──────────────────────────┐
   │  LouageConnect (8000)    │   orchestrateur, graphe, Saga,
   │  louageconnect.db        │   notifications, supervision
   └────┬────────────────┬────┘
        │ SOAP 1.1       │ REST + OpenAPI
        │ (Zeep)         │ (HTTPX)
        ▼                ▼
  ┌────────────┐   ┌────────────┐
  │ Gafsa 8081 │   │ Sfax 8082  │   deux stations indépendantes,
  │  gafsa.db  │   │  sfax.db   │   qui ne se connaissent pas
  └────────────┘   └────────────┘
        │                │
        └── webhooks ────┘──────► /webhooks/stations (plateforme)
```

### Ce que le projet ne fait pas, volontairement

* **Pas d'annuaire dynamique, pas d'UDDI.** Les stations partenaires sont
  déclarées dans un fichier de configuration lisible,
  `louage-connect/config/stations.yaml`, avec pour chacune l'adresse de son
  contrat, le protocole, la liaison WSDL attendue et le **nom de la variable
  d'environnement** qui porte son secret. `/sante` l'affiche :
  `annuaire_dynamique: false`.
* **Pas de machine virtuelle, pas de Docker.** Quatre processus ordinaires.
  Le JDK et Maven sont portables dans `tools/` ; rien n'est installé sur le
  système, le `PATH` de l'utilisateur n'est pas modifié.
* **Pas d'apprentissage automatique.** Les estimations d'attente et les
  analyses de la demande sont des calculs statistiques explicites
  (moyennes, quantiles, taux d'arrivée observés), dont la qualité est
  annoncée dans la réponse (`MESUREE`, `ESTIMEE`, `INDISPONIBLE`).
* **Pas d'exposition réseau.** Les quatre services n'écoutent que sur
  `127.0.0.1`, et la liste des origines autorisées est limitée aux ports de
  développement du front.
* **Pas de données simulées dans l'application.** Aucune réponse n'est
  codée en dur : chaque donnée affichée vient d'un appel de service Web, et
  les destinations proposées sont celles que les stations publient, pas
  celles du fichier de configuration.

---

## 2. Prérequis

| Outil | Version utilisée ici | Comment il est obtenu |
|---|---|---|
| Windows | 11 | — |
| Windows PowerShell | 5.1 | fourni par le système |
| Python | 3.11.9 | déjà présent sur le poste, dans le `PATH` |
| Node.js / npm | 24 / 11 | déjà présents dans le `PATH` |
| JDK | Temurin 21.0.13.1 | **portable**, dans `tools/jdk-21.0.13.1+2` |
| Maven | 3.9.9 | **portable**, dans `tools/apache-maven-3.9.9` |

Aucune étape n'exige de privilèges administrateur.

---

## 3. Installation

```powershell
powershell -ExecutionPolicy Bypass -File scripts\installer.ps1
```

Le script crée un environnement virtuel Python par application
(`louage-connect\.venv`, `station-sfax\.venv`), installe leurs dépendances,
télécharge les dépendances Maven de la station de Gafsa et installe les
paquets npm de l'interface. Pour seulement contrôler l'état du poste sans
rien installer : `-Verifier`.

### Secrets

Les trois applications ne lisent leurs secrets que dans des **variables
d'environnement** ; aucun secret n'est écrit dans leur code.

```powershell
Copy-Item scripts\secrets.exemple.ps1 scripts\secrets.ps1
notepad scripts\secrets.ps1
```

`scripts\secrets.ps1` n'est jamais partagé. Les scripts le chargent
automatiquement s'il existe. S'il est absent, chaque application retombe sur
sa valeur de développement — acceptable tant que les services n'écoutent que
sur `127.0.0.1`, et signalé à chaque démarrage. Le modèle explique la
correspondance entre les noms attendus par les stations
(`GAFSA_SERVICE_KEY`, `SFAX_SERVICE_KEY`, …) et ceux que la plateforme
déclare dans son catalogue (`LC_CLE_GAFSA`, `LC_CLE_SFAX`, …).

---

## 4. Démarrage, arrêt, état

```powershell
powershell -ExecutionPolicy Bypass -File scripts\demarrer-tout.ps1
```

Les quatre processus sont lancés dans l'ordre — les deux stations, puis la
plateforme, puis l'interface — et le script ne rend la main qu'après avoir
vérifié le point de santé de chacun. Un service déjà en écoute n'est pas
redémarré. Les journaux sont dans `journaux/`.

| Script | Rôle |
|---|---|
| `scripts\demarrer-tout.ps1` | démarre tout ; `-SansWeb`, `-Redemarrer`, `-Seulement gafsa,sfax` |
| `scripts\arreter-tout.ps1` | arrête les processus **du projet** ; un programme étranger qui occuperait un port est signalé, jamais tué (sauf `-Force`) |
| `scripts\etat.ps1` | ports, processus, puis l'état d'intégration mesuré par la plateforme ; `-Detaille` ajoute les derniers appels et les indicateurs Saga |
| `scripts\tester-tout.ps1` | les quatre suites de tests ; `-SansLent`, `-Demarrer`, `-Seulement integration` |
| `scripts\simuler.ps1` | simulateur de trafic sur les vrais services ; `-Profil`, `-Mode manuel`, `-Vitesse`, `-Voyageurs`, `-Concurrence`, `-PanneStation` |
| `scripts\experience-ab.ps1` | expérience comparative A/B ; `-Voyageurs`, `-DemandeLocale`, `-Graines 1,2,3` |
| `scripts\scenario-panne.ps1` | éprouve une vraie panne de la station de Sfax, puis son retour ; `-SansRedemarrage` |
| `scripts\installer.ps1` | dépendances ; `-Verifier`, `-SansWeb` |
| `scripts\environnement.ps1` | chemins et fonctions partagés (à dot-sourcer, ne démarre rien) |

> Avec `powershell -File`, un paramètre à plusieurs valeurs s'écrit en une
> seule chaîne : `-Seulement sfax,plateforme`.

Adresses une fois démarré :

* interface web — <http://127.0.0.1:5173/>
* plateforme, documentation interactive — <http://127.0.0.1:8000/docs>
* station de Gafsa, WSDL — <http://127.0.0.1:8081/ws/station.wsdl>
* station de Sfax, OpenAPI — <http://127.0.0.1:8082/docs>

### Réinitialisation

Chaque application se remet à zéro **par sa propre opération
d'administration** : rien n'est écrit dans la base d'un service depuis
l'extérieur.

Les appels ci-dessous demandent la clé d'administration de chaque service.
Sans `scripts\secrets.ps1`, les services utilisent leurs valeurs de
développement : `dev-cle-admin-gafsa`, `dev-cle-admin-sfax`,
`dev-cle-admin-louageconnect`. Chargez d'abord vos propres secrets si vous en
avez posé (voir « Secrets », §3), ce qui définit `GAFSA_ADMIN_KEY`,
`SFAX_ADMIN_KEY` et `LC_CLE_ADMIN` dans la session :

```powershell
. .\scripts\secrets.ps1
```

Les trois services d'un coup, dans l'état de démonstration — une simulation
de durée nulle ne joue aucun trafic et se contente de la remise à zéro (elle
dépose tout de même un rapport vide dans `simulateur\resultats\`) :

```powershell
powershell -ExecutionPolicy Bypass -File scripts\simuler.ps1 -Duree 0
```

Une station seule, sans toucher aux autres :

```powershell
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8081/agent/admin/reinitialiser?confirmation=REINITIALISER-GAFSA" -Headers @{ "X-API-Key" = $(if ($env:GAFSA_ADMIN_KEY) { $env:GAFSA_ADMIN_KEY } else { "dev-cle-admin-gafsa" }) }
```

```powershell
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8082/admin/reinitialiser?confirmation=REINITIALISER-SFAX" -Headers @{ "X-API-Key" = $(if ($env:SFAX_ADMIN_KEY) { $env:SFAX_ADMIN_KEY } else { "dev-cle-admin-sfax" }) }
```

La plateforme seule — les stations gardent leurs données, elles sont
autonomes ; `conserver_voyageurs=false` supprime aussi les comptes créés :

```powershell
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/admin/reinitialiser?conserver_voyageurs=true" -Headers @{ "X-API-Key" = $(if ($env:LC_CLE_ADMIN) { $env:LC_CLE_ADMIN } else { "dev-cle-admin-louageconnect" }) }
```

La confirmation littérale est exigée par les stations : une remise à zéro ne
part pas d'un appel distrait. L'horloge simulée revient à l'heure réelle
avec `POST /admin/horloge` et `{"mode": "REEL"}`, ce que `simuler.ps1` fait
déjà en terminant.

Pour repartir des bases vides, arrêtez tout puis supprimez `data\*.db` : les
trois applications recréent leur schéma et leurs données initiales au
démarrage suivant.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\arreter-tout.ps1
```

---

## 5. Les contrats

### Station de Gafsa — SOAP

Contrat d'abord : le XSD (`src/main/resources/xsd/station.xsd`) définit les
messages, et le WSDL est engendré à partir de lui. Le XSD **contraint
réellement** les valeurs (`xs:pattern` sur les codes et les identifiants,
`minLength`, `maxInclusive` sur le nombre de places) : un message hors
contrat est refusé avant d'atteindre le métier.

Une seule liaison est publiée, en **SOAP 1.1**
(`setCreateSoap12Binding(false)`) : un contrat sans ambiguïté de protocole.
Le port attendu est nommé dans `stations.yaml`, pour que le protocole
effectif ne dépende jamais de l'ordre des éléments du contrat.

* authentification par **SOAP Header** `Authentification/cleService`, ou par
  jeton pour un agent ;
* erreurs métier en **SOAP Fault** avec un détail structuré
  `<ErreurMetier>` : `code`, `message`, `details` ;
* codes stables : `NON_AUTHENTIFIE`, `RESSOURCE_INTROUVABLE`,
  `PLACES_INSUFFISANTES`, `TRANSITION_INTERDITE`, `QUOTA_DEPASSE`, …

La station expose en plus une **façade JSON privée** sous `/agent/**` pour
ses propres agents. Ce n'est pas le contrat d'intégration : la plateforme
n'utilise que SOAP.

### Station de Sfax — REST

OpenAPI 3 engendré par FastAPI. Les points notables :

* `POST /reservations` accepte un en-tête **`Idempotency-Key`** : `201` à la
  création, `200` au rejeu avec la même réservation, `409` en cas de
  conflit ;
* l'annulation est un `DELETE /reservations/{code}?motif=…` — le motif passe
  en paramètre de requête, pas dans un corps de `DELETE` ;
* les erreurs ont la même forme partout : `{"erreur": {"code", "message",
  "details"}}`.

### Plateforme — REST

`/recherche`, `/reservations`, `/voyages/**` pour le voyageur ;
`/webhooks/stations` pour les stations ; `/supervision/**` pour le tableau de
bord technique ; `/admin/**` protégé par clé. `/supervision/contrats` montre
les contrats réellement publiés par les stations, relus à chaud.

---

## 6. Comment l'intégration est faite

**Adaptateurs et modèle pivot.** `app/adaptateurs/soap.py` et
`app/adaptateurs/rest.py` implémentent la même interface
(`app/adaptateurs/base.py`) et traduisent chacun le vocabulaire de sa
station vers un **modèle pivot** commun (`app/modele/`). Le reste de la
plateforme ignore si une station parle SOAP ou REST ; les identifiants y
sont globaux, de la forme `station:local`.

**Graphe et recherche.** `app/services/graphe.py` construit le graphe des
liaisons à partir des destinations publiées par les stations, et
`app/services/recherche.py` en déduit les itinéraires directs ou avec une
correspondance, en respectant une marge de correspondance configurée. Une
destination ajoutée dans une station apparaît dans `/reseau` sans
redémarrage — un test d'intégration le vérifie, dans les deux sens.

**Saga avec compensation.** Deux stations autonomes n'offrent pas de
transaction distribuée. `app/services/saga.py` orchestre donc des étapes
(`RESERVER`, `CONFIRMER`) et sait les **défaire** (`ANNULER`) :

* états du workflow : `CREE`, `EN_COURS`, `PLACES_BLOQUEES`, `CONFIRME`,
  `ECHEC_COMPENSE`, `ECHEC_PARTIEL`, `ECHEC`, `ANNULE`, `EXPIRE` ;
* état de compensation : `NON_REQUISE`, `REUSSIE`, `PARTIELLE`,
  `IMPOSSIBLE` ;
* chaque étape porte une clé stable `{workflow_id}:{rang}:{ACTION}`, ce qui
  rend le rejeu sûr ;
* une compensation est enregistrée **sur l'étape qu'elle défait**, à l'état
  `COMPENSEE`, avec la réponse de la station.

Si le second segment échoue, le premier est libéré : le test
`test_saga.py` le provoque réellement et va vérifier **chez la station** que
la place est revenue. Une compensation impossible n'est pas perdue :
`/admin/rejouer-compensations` la reprend.

**Causes d'échec et disjoncteur.** Toute défaillance est classée —
`INJOIGNABLE`, `DELAI_DEPASSE`, `REPONSE_INVALIDE`, `FAUTE_METIER`,
`ERREUR_SERVEUR` — et un disjoncteur par station (seuil 4 échecs,
réouverture après 20 s) évite d'insister. Quand une station manque, la
plateforme répond en mode **dégradé** et le dit, en nommant la station
absente.

**Événements et temps réel.** Les stations publient leurs événements par
webhook, avec une file locale persistée : elles restent autonomes si la
plateforme est arrêtée, et réémettent jusqu'à l'accusé. La livraison est
donc « au moins une fois » et la plateforme **dédoublonne** sur
`X-Event-Id` ; `X-Station-Id` est obligatoire, car la clé de webhook ne dit
pas qui émet. Côté navigateur, deux canaux WebSocket
(`/ws/voyageur`, `/ws/technique`) ; la notification est **persistée avant
d'être diffusée**, et un client qui s'est déconnecté rattrape le manque par
`/notifications/manquees?dernier_id=…`.

**Horloge simulée.** Les délais métier (expiration d'un blocage de place,
délai de présentation, marge de correspondance) suivent une horloge que l'on
peut avancer, propagée aux trois services. Les **jetons de session** sont au
contraire datés sur l'horloge réelle : une session se compte en temps réel,
et un jeton daté sur une horloge avancée serait refusé par la bibliothèque
JWT comme « émis dans le futur ». Deux tests de non-régression gardent cette
distinction.

**Règles métier, publiées et non devinées.** Chaque station publie ses
règles (seuil « presque complet », durée de blocage, délai de présentation,
quota de réservation en ligne, occupation minimale pour un départ forcé).
Le simulateur et les tests les **lisent** chez la station ; aucune valeur
n'est recopiée côté client.

---

## 7. L'interface

`louage-web`, quatre espaces :

1. **Espace voyageur** — recherche d'itinéraire, réservation d'un voyage en
   une ou deux étapes, suivi en temps réel, annulation.
2. **Agent — Gafsa** — guichet, files d'attente, louages, départs, pour la
   station SOAP.
3. **Agent — Sfax** — le même métier, sur la station REST.
4. **Tableau de bord technique** — appels de services Web observés en
   direct, protocole par protocole, workflows Saga et leurs compensations,
   santé des stations, disjoncteurs, événements reçus.

Chaque espace indique la cible qu'il interroge : les deux espaces agent
parlent **directement à leur station**, jamais par la plateforme. C'est ce
qui rend visible l'autonomie des stations.

---

## 8. Tests

```powershell
powershell -ExecutionPolicy Bypass -File scripts\tester-tout.ps1
```

| Suite | Où | Nombre | Ce qu'elle couvre |
|---|---|---|---|
| Station de Gafsa (JUnit) | `station-gafsa/src/test` | 26 | cycle de vie métier ; **véritables enveloppes SOAP** envoyées sur HTTP, WSDL, XSD, SOAP Header, SOAP Fault |
| Station de Sfax (pytest) | `station-sfax/tests` | 46 | règles métier, contrat REST, sécurité |
| Plateforme (pytest) | `louage-connect/tests` | 77 | catalogue, graphe, modèle pivot, sécurité |
| Intégration (pytest) | `tests_integration` | 142 | les trois services réellement démarrés |

La suite d'intégration **échoue** si les services ne tournent pas : un test
d'intégration qui passe parce que sa cible est absente ne vaut rien. Elle se
décompose en :

* `test_contrats.py` — le WSDL se charge dans Zeep, le XSD compile et refuse
  réellement une valeur hors facette, l'OpenAPI de Sfax déclare bien
  `Idempotency-Key` ; et le jeton d'agent d'une station ne vaut rien chez
  l'autre, pas plus que sa clé de service ;
* `test_soap_gafsa.py`, `test_rest_sfax.py` — chaque opération, ses erreurs,
  son idempotence ;
* `test_plateforme.py` — origine des données, destination ajoutée en station
  et vue par la plateforme, tarifs composés égaux à la somme des tarifs
  publiés, traçabilité par identifiant de corrélation, absence de fuite de
  secret ;
* `test_saga.py` — compensation réelle d'un premier segment après l'échec du
  second, rejeu idempotent, propriété d'un voyage ;
* `test_metier.py` — les mêmes 12 règles vérifiées **sur les deux
  stations** ;
* `test_concurrence.py` — la dernière place disputée par plusieurs clients
  simultanés : un seul gagnant, vérifié chez la station ;
* `test_evenements.py` — dédoublonnage des webhooks, WebSocket, rattrapage
  sans trou après une vraie coupure ;
* `test_fiabilite.py` — pannes injectées par un relais HTTP placé devant une
  vraie station (coupure, lenteur, corruption, **réponse perdue**),
  disjoncteur, et plateforme **tuée en pleine orchestration** puis
  redémarrée : le workflow se résout, aucune place ne reste bloquée.

Les tests marqués `lent` et `panne` (10) sont écartés par `-SansLent`.

Le relais de pannes ne fabrique aucune réponse métier : il reproduit des
défaillances de réseau que l'on ne peut pas provoquer autrement sur un poste
local, et la station derrière reste la vraie station avec sa vraie base.

---

## 9. Simulation et expérience comparative

```powershell
powershell -ExecutionPolicy Bypass -File scripts\simuler.ps1
powershell -ExecutionPolicy Bypass -File scripts\experience-ab.ps1
```

Le **simulateur** (`simulateur/simulation.py`) joue une journée de trafic :
des voyageurs arrivent, prennent une place au guichet ou réservent en ligne,
les louages se remplissent et partent, certains voyageurs annulent et
d'autres ne se présentent pas. Chaque action est un appel de service Web
réel ; les seuils respectés sont ceux que les stations publient. Les
résultats vont dans `simulateur/resultats/` (JSON complet, CSV par pas).

Il se règle par le lanceur :

| Option | Effet |
|---|---|
| `-Profil` | `journee-normale`, `heure-pointe`, `forte-demande`, `faible-demande`, `plat` : le profil fixe la part de demande en ligne et module les arrivées selon l'heure simulée |
| `-Mode manuel` | l'opérateur avance pas à pas ; `t` affiche l'état des stations, `q` termine |
| `-Duree`, `-Pas`, `-Vitesse` | fenêtre simulée, granularité, et vitesse propagée à l'horloge des trois services |
| `-Arrivees`, `-Voyageurs` | débit par pas, et plafond total de voyageurs |
| `-PartEnLigne`, `-PartPresentation`, `-PartAnnulation` | part réservant par la plateforme, part se présentant au check-in, part annulant ; le reste est une absence |
| `-Concurrence` | réservations simultanées sur une même liaison à chaque pas |
| `-PanneStation`, `-PanneDebut`, `-PanneDuree` | la station nommée est **réellement arrêtée** par les scripts du projet, puis relancée |
| `-Graine` | une même graine rejoue la même journée |
| `-SansReinitialisation` | enchaîne sur l'état courant au lieu de repartir de l'état de démonstration |

La panne du simulateur et `scripts\scenario-panne.ps1` ne simulent rien :
le processus de la station est arrêté. Aucun service n'a de « mode panne »,
qui serait une fiction installée dans l'application finale.

`scripts\scenario-panne.ps1` éprouve cette panne pas à pas et vérifie
18 constats : la plateforme détecte l'indisponibilité, Sfax disparaît des
recherches qui en dépendent sans emporter Gafsa, une réservation qui
l'exige est refusée franchement, le disjoncteur s'ouvre puis se referme, et
le retour de la station rend les itinéraires composés de nouveau
réservables.

L'**expérience A/B** (`simulateur/experience_ab.py`) compare deux manières
de faire le même voyage Gafsa → Gabès, qui exige une correspondance à Sfax :
sans plateforme, le voyageur n'a que ce qu'une station publie et avance de
proche en proche ; avec la plateforme, l'itinéraire est composé et les deux
segments sont engagés avant le départ. Les deux bras partent du même état
initial, avec les mêmes acteurs et la même demande locale concurrente.
`-Graines 1,2,3` rejoue l'expérience sur plusieurs graines et agrège les
répétitions, chaque exécution restant lisible à part dans le JSON.

Le rapport publie les indicateurs métier (attente physique moyenne et
médiane, temps entre l'intention et le départ, déplacements inutiles,
correspondances réussies et manquées, départs et voyageurs vus par les
stations, réservations expirées et annulées) et les indicateurs techniques
(temps de composition d'itinéraire, temps d'orchestration Saga, temps de
réponse par protocole, taux d'erreur, compensations, doubles réservations).
Les hypothèses de comportement retenues sont écrites dans le code et
reproduites dans chaque rapport. Les durées viennent des estimations que les
stations publient elles-mêmes, et les comptages des écarts entre leurs
propres statistiques avant et après le bras.

Le rapport dit explicitement ce que l'expérience **ne** montre pas : la
plateforme ne crée aucune place. Les places gagnées par les voyageurs du
scénario B sont autant de places que la demande locale n'a pas obtenues.

---

## 10. Arborescence

```
LouageConnect/
├── station-gafsa/        station SOAP (Java, Spring Boot)
│   ├── src/main/resources/xsd/station.xsd      contrat, écrit d'abord
│   └── src/test/java/…                         26 tests JUnit
├── station-sfax/         station REST (Python, FastAPI)
├── louage-connect/       plateforme d'intégration
│   ├── app/adaptateurs/  SOAP (Zeep) et REST (HTTPX) vers le modèle pivot
│   ├── app/services/     graphe, recherche, saga, événements, notifications
│   └── config/stations.yaml   catalogue des stations partenaires
├── louage-web/           interface React (quatre espaces)
├── simulateur/           trafic simulé et expérience A/B + resultats/
├── tests_integration/    142 tests contre les services démarrés
├── scripts/              automatisation PowerShell
├── data/                 une base SQLite par application
├── journaux/             sorties des processus démarrés par les scripts
├── tools/                JDK et Maven portables
├── pytest.ini            configuration des tests d'intégration
└── PROGRESS.md           état d'avancement, étape par étape
```

---

## 11. Dépannage

| Symptôme | Cause et remède |
|---|---|
| `demarrer-tout.ps1` : « le port est occupé par … » | un ancien processus survit : `scripts\arreter-tout.ps1`, puis relancer |
| La station de Gafsa met longtemps à répondre | premier démarrage : Maven compile ; voir `journaux\gafsa.log` |
| La suite d'intégration sort tout de suite | les services ne tournent pas ; `scripts\tester-tout.ps1 -Demarrer` |
| `scripts\etat.ps1` affiche une horloge `SIMULE` | une simulation s'est interrompue ; `POST /admin/horloge` avec `{"mode": "REEL"}`, ou relancer `scripts\simuler.ps1` qui remet l'heure en terminant |
| L'interface dit « service injoignable » | la plateforme est arrêtée ou son port a changé ; `scripts\etat.ps1` |
| Caractères accentués abîmés dans une console | les scripts forcent l'UTF-8 ; ouvrir une nouvelle fenêtre PowerShell |

## 12. Limites connues

* Les stations sont deux ; en ajouter une troisième demande une entrée dans
  `stations.yaml` et, si son protocole diffère, un adaptateur.
* La recherche d'itinéraire est limitée à une correspondance
  (`correspondances_max: 1`), paramètre de configuration.
* Les bases SQLite conviennent à un poste local, pas à plusieurs écritures
  concurrentes soutenues venues de plusieurs machines.
* L'authentification est volontairement simple : jetons signés et clés de
  service, sans fournisseur d'identité externe.
* Les parcours des quatre interfaces ont été vérifiés **en marche**, dans un
  navigateur, et les défauts trouvés sont corrigés ; il n'y a pas de suite
  de tests automatisée côté React — `louage-web` n'embarque ni Vitest ni
  Playwright.
* Douze des treize types d'événements cités au cahier des charges sont
  implémentés. `CorrespondanceModifiee` ne l'est pas : rien n'avertit
  aujourd'hui qu'une correspondance déjà engagée a changé.
