<#
.SYNOPSIS
    État des quatre processus et des liaisons entre services.

.DESCRIPTION
    Deux niveaux de contrôle :

    1. le poste  — qui écoute sur quel port, avec quel processus ;
    2. l'intégration — ce que la plateforme voit de ses stations, mesuré
       maintenant par ses propres appels SOAP et REST (point
       « /supervision/stations »), sans jamais ouvrir la base d'une station.

    Le second niveau est le seul qui démontre que les services Web
    fonctionnent : un port ouvert ne prouve rien.

.PARAMETER Detaille
    Affiche aussi les derniers appels de services Web et les indicateurs de
    la Saga.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\etat.ps1
#>
[CmdletBinding()]
param([switch]$Detaille)

. "$PSScriptRoot\environnement.ps1"

function Get-Json {
    param([string]$Url, [int]$Delai = 8)
    try {
        return Invoke-RestMethod -Uri $Url -TimeoutSec $Delai
    } catch {
        return $null
    }
}

Write-Titre "Processus et ports"

$tableau = @()
foreach ($service in $Services) {
    $ecoute = Test-PortEnEcoute -Port $service.Port
    $sante  = $false
    if ($ecoute) { $sante = Test-SanteService -Url $service.Sante }
    $occupants = @()
    if ($ecoute) { $occupants = Get-ProcessusDuPort -Port $service.Port }
    $description = "-"
    if ($occupants) {
        $description = ($occupants | ForEach-Object {
            "$($_.Nom)/$($_.ProcessId)" }) -join " "
    }
    $etat = "arrêté"
    if ($ecoute -and $sante) { $etat = "OK" }
    elseif ($ecoute)         { $etat = "port ouvert, santé muette" }

    $tableau += [pscustomobject]@{
        Service   = $service.Cle
        Port      = $service.Port
        Etat      = $etat
        Processus = $description
        Sante     = $service.Sante
    }
}
$tableau | Format-Table -AutoSize | Out-String | Write-Host

$plateforme = Get-Json "http://127.0.0.1:8000/sante"
if (-not $plateforme) {
    Write-Alerte ("La plateforme ne répond pas : l'état d'intégration ne " +
                  "peut pas être mesuré. Démarrage : scripts\demarrer-tout.ps1")
    exit 1
}

Write-Titre "Plateforme"
Write-Host "  Version ............ $($plateforme.version) (contrat $($plateforme.version_contrat))"
Write-Host "  Base de données .... $($plateforme.base_de_donnees)"
Write-Host "  Horloge ............ $($plateforme.horloge.mode) (x$($plateforme.horloge.vitesse))"
Write-Host "  Catalogue .......... $($plateforme.catalogue.stations_actives)/$($plateforme.catalogue.stations_declarees) stations actives, annuaire dynamique : $($plateforme.catalogue.annuaire_dynamique)"

Write-Titre "Stations vues par leurs services Web"
$supervision = Get-Json "http://127.0.0.1:8000/supervision/stations" 20
if (-not $supervision) {
    Write-Echec "La plateforme n'a pas rendu l'état de ses stations."
    exit 1
}

foreach ($station in $supervision.stations) {
    $couleur = "Green"
    if (-not $station.joignable) { $couleur = "Red" }
    Write-Host ""
    Write-Host ("  {0,-8} {1,-5} {2}" -f $station.station_id, $station.protocole,
                $station.statut) -ForegroundColor $couleur
    Write-Host "    contrat ......... $($station.version_contrat) (compatible : $($station.contrat_compatible))"
    if ($station.joignable) {
        Write-Host "    appel mesuré .... $($station.duree_appel_ms) ms"
        Write-Host "    louages actifs .. $($station.louages_actifs)"
        Write-Host "    événements ...... $($station.evenements_en_attente) en attente"
    } else {
        Write-Host "    cause ........... $($station.cause) — $($station.erreur)" -ForegroundColor Red
    }
    Write-Host "    disjoncteur ..... $($station.disjoncteur.etat) ($($station.disjoncteur.echecs_consecutifs)/$($station.disjoncteur.seuil) échecs)"
}

Write-Host ""
if ($supervision.degradee) {
    Write-Alerte ("Intégration dégradée : " +
                  "$($supervision.stations_joignables)/$($supervision.stations_declarees) stations joignables.")
} else {
    Write-Succes ("Intégration complète : " +
                  "$($supervision.stations_joignables)/$($supervision.stations_declarees) stations joignables.")
}

if ($Detaille) {
    Write-Titre "Appels de services Web émis"
    $appels = Get-Json "http://127.0.0.1:8000/supervision/appels/statistiques"
    if ($appels) { $appels | Format-List | Out-String | Write-Host }

    Write-Titre "Orchestration Saga"
    $saga = Get-Json "http://127.0.0.1:8000/supervision/saga"
    if ($saga) { $saga | Format-List | Out-String | Write-Host }

    Write-Titre "Derniers appels"
    $derniers = Get-Json "http://127.0.0.1:8000/supervision/appels?limite=10"
    if ($derniers -and $derniers.appels) {
        $derniers.appels | Select-Object horodatage, station_id, protocole,
            operation, succes, duree_ms | Format-Table -AutoSize |
            Out-String | Write-Host
    }
}

exit 0
