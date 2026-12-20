<#
    Modèle de fichier de secrets.

    Copiez-le en « scripts\secrets.ps1 » et remplacez chaque valeur. Ce
    fichier-ci est un modèle : il ne contient aucun secret réel et peut être
    partagé. « secrets.ps1 », lui, ne doit jamais être partagé ni versionné.

    Les trois applications ne lisent que des variables d'environnement : aucun
    secret n'est écrit dans leur code ni dans leur configuration. Sans
    « secrets.ps1 », chacune retombe sur sa valeur de développement, suffisante
    sur un poste local dont les services n'écoutent que sur 127.0.0.1.

    Les clés doivent rester cohérentes entre les applications :
      * GAFSA_SERVICE_KEY / GAFSA_ADMIN_KEY : attendues par la station de
        Gafsa ; la plateforme les présente sous les noms LC_CLE_GAFSA et
        LC_CLE_ADMIN_GAFSA, déclarés dans son catalogue
        « louage-connect\config\stations.yaml » ;
      * SFAX_SERVICE_KEY / SFAX_ADMIN_KEY : idem pour Sfax, côté plateforme
        LC_CLE_SFAX et LC_CLE_ADMIN_SFAX ;
      * LOUAGECONNECT_WEBHOOK_KEY : clé que les deux stations présentent à la
        plateforme, qui la vérifie sous le nom LC_CLE_WEBHOOK.
    Les affectations de la dernière section font cette correspondance une fois
    pour toutes : il n'y a jamais deux valeurs à garder en phase à la main.
#>

# --- Station de Gafsa (Java / SOAP, port 8081) ----------------------------- #
$env:GAFSA_SERVICE_KEY   = "a-remplacer-cle-service-gafsa"
$env:GAFSA_ADMIN_KEY     = "a-remplacer-cle-admin-gafsa"
$env:GAFSA_JWT_SECRET    = "a-remplacer-secret-jwt-gafsa-32-caracteres-min"
$env:GAFSA_AGENT_PASSWORD = "a-remplacer-mot-de-passe-agent-gafsa"

# --- Station de Sfax (Python / REST, port 8082) ---------------------------- #
$env:SFAX_SERVICE_KEY    = "a-remplacer-cle-service-sfax"
$env:SFAX_ADMIN_KEY      = "a-remplacer-cle-admin-sfax"
$env:SFAX_JWT_SECRET     = "a-remplacer-secret-jwt-sfax-32-caracteres-min"
$env:SFAX_AGENT_PASSWORD = "a-remplacer-mot-de-passe-agent-sfax"

# --- Plateforme LouageConnect (port 8000) ---------------------------------- #
$env:LC_JWT_SECRET       = "a-remplacer-secret-jwt-plateforme"
$env:LC_CLE_ADMIN        = "a-remplacer-cle-admin-plateforme"

# --- Clé commune des webhooks stations -> plateforme ----------------------- #
# La même valeur des deux côtés : les stations l'envoient, la plateforme la
# vérifie.
$env:LOUAGECONNECT_WEBHOOK_KEY = "a-remplacer-cle-webhook"
$env:LC_CLE_WEBHOOK            = $env:LOUAGECONNECT_WEBHOOK_KEY

# --- Correspondance plateforme <-> stations, et banc de test -------------- #
# La plateforme et tests_integration\ interrogent les stations comme des
# clients externes : il leur faut exactement les mêmes clés.
# (tests_integration\ lit en plus SFAX_ADMIN_KEY et GAFSA_*_PASSWORD, déjà
#  posées ci-dessus.)
$env:LC_CLE_GAFSA        = $env:GAFSA_SERVICE_KEY
$env:LC_CLE_ADMIN_GAFSA  = $env:GAFSA_ADMIN_KEY
$env:LC_CLE_SFAX         = $env:SFAX_SERVICE_KEY
$env:LC_CLE_ADMIN_SFAX   = $env:SFAX_ADMIN_KEY
