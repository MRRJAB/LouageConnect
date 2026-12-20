<#
.SYNOPSIS
    Arrête les services de LouageConnect démarrés depuis ce projet.

.DESCRIPTION
    Le script n'arrête qu'un processus dont la ligne de commande se trouve
    dans le dossier du projet : un autre programme qui écouterait sur l'un
    de ces ports est signalé, jamais tué. Les identifiants notés au
    démarrage servent de première piste, mais c'est le propriétaire réel du
    port qui est arrêté — « mvn spring-boot:run » lance une machine Java
    fille, et c'est elle qui écoute.

.PARAMETER Seulement
    Limite l'arrêt à certains services : gafsa, sfax, plateforme, web.
    Plusieurs valeurs se séparent par une virgule : -Seulement web,plateforme

.PARAMETER Force
    Arrête aussi un processus étranger au projet qui occupe l'un des ports.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\arreter-tout.ps1
#>
[CmdletBinding()]
param(
    [string[]]$Seulement,
    [switch]$Force
)

. "$PSScriptRoot\environnement.ps1"

Write-Titre "Arrêt de LouageConnect"

$choisis = $Services
if ($Seulement) {
    $choisis = @()
    foreach ($cle in (Split-ClesLouage -Valeurs $Seulement `
                          -Permises @("gafsa", "sfax", "plateforme", "web"))) {
        $choisis += (Get-ServiceLouage -Cle $cle)
    }
}

# On arrête dans l'ordre inverse du démarrage : l'interface, puis la
# plateforme, puis les stations qu'elle consomme.
$inverse = @()
for ($i = $choisis.Count - 1; $i -ge 0; $i--) { $inverse += $choisis[$i] }

$restants = @()

foreach ($service in $inverse) {
    Write-Host ""
    Write-Host "  $($service.Nom) — port $($service.Port)" -ForegroundColor White

    $fichierPid = Get-CheminPid -Service $service
    $occupants  = Get-ProcessusDuPort -Port $service.Port

    if (-not $occupants) {
        Write-Etape "aucun processus en écoute"
        if (Test-Path $fichierPid) { Remove-Item $fichierPid -Force }
        continue
    }

    foreach ($occupant in $occupants) {
        if (-not $occupant.DuProjet -and -not $Force) {
            Write-Alerte ("laissé en place : $($occupant.Nom) (PID " +
                          "$($occupant.ProcessId)) n'appartient pas au projet")
            Write-Host "      $($occupant.Ligne)" -ForegroundColor DarkGray
            Write-Alerte "Utilisez -Force pour l'arrêter malgré tout."
            $restants += $service
            continue
        }
        try {
            Stop-Process -Id $occupant.ProcessId -Force -ErrorAction Stop
            Write-Succes "arrêté : $($occupant.Nom) (PID $($occupant.ProcessId))"
        } catch {
            Write-Echec "impossible d'arrêter le PID $($occupant.ProcessId) : $($_.Exception.Message)"
            $restants += $service
        }
    }

    # Le lanceur Maven, s'il survit à l'arrêt de sa machine Java fille.
    if (Test-Path $fichierPid) {
        $idNote = (Get-Content $fichierPid -Raw).Trim()
        if ($idNote -match "^\d+$") {
            $lanceur = Get-Process -Id ([int]$idNote) -ErrorAction SilentlyContinue
            if ($lanceur) {
                try {
                    Stop-Process -Id $lanceur.Id -Force -ErrorAction Stop
                    Write-Etape "lanceur arrêté : $($lanceur.ProcessName) (PID $($lanceur.Id))"
                } catch { }
            }
        }
        Remove-Item $fichierPid -Force
    }

    $limite = (Get-Date).AddSeconds(10)
    while ((Get-Date) -lt $limite) {
        if (-not (Test-PortEnEcoute -Port $service.Port)) { break }
        Start-Sleep -Milliseconds 300
    }
    if (Test-PortEnEcoute -Port $service.Port) {
        Write-Alerte "le port $($service.Port) est encore en écoute"
    }
}

Write-Host ""
if ($restants.Count -gt 0) {
    Write-Alerte "Des processus étrangers au projet occupent encore des ports."
    exit 1
}
Write-Succes "Arrêt terminé."
exit 0
