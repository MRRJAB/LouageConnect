<#
.SYNOPSIS
    Démarre les deux stations, la plateforme et l'interface web, puis attend
    que chaque service réponde à son point de santé.

.DESCRIPTION
    Les quatre applications sont lancées comme des processus indépendants,
    exactement comme elles tournent en exploitation : deux stations
    autonomes, une plateforme qui les consomme par leurs services Web, une
    interface de navigateur. Rien n'est conteneurisé, rien n'est exposé
    au-delà de 127.0.0.1.

    Un service déjà en écoute n'est pas redémarré. Le script ne rend la main
    qu'après avoir vérifié la santé de chacun ; s'il manque un service, il
    sort en erreur et indique le journal à consulter.

.PARAMETER Seulement
    Limite le démarrage à certains services : gafsa, sfax, plateforme, web.
    Plusieurs valeurs se séparent par une virgule : -Seulement gafsa,sfax

.PARAMETER SansWeb
    Ne démarre pas l'interface web (utile avant les tests d'intégration, qui
    n'en ont pas besoin).

.PARAMETER Redemarrer
    Arrête d'abord ce qui tourne déjà, puis redémarre.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\demarrer-tout.ps1
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\demarrer-tout.ps1 -SansWeb
#>
[CmdletBinding()]
param(
    [string[]]$Seulement,
    [switch]$SansWeb,
    [switch]$Redemarrer
)

. "$PSScriptRoot\environnement.ps1"

Write-Titre "Démarrage de LouageConnect"

# $Services vient de environnement.ps1 : la description des quatre services.
$choisis = $Services
if ($Seulement) {
    $choisis = @()
    foreach ($cle in (Split-ClesLouage -Valeurs $Seulement `
                          -Permises @("gafsa", "sfax", "plateforme", "web"))) {
        $choisis += (Get-ServiceLouage -Cle $cle)
    }
} elseif ($SansWeb) {
    $choisis = $Services | Where-Object { $_.Cle -ne "web" }
}

if ($Redemarrer) {
    Write-Etape "Arrêt préalable des services déjà en cours"
    & (Join-Path $PSScriptRoot "arreter-tout.ps1") | Out-Null
}

Initialize-Journaux
Initialize-Secrets
Initialize-JavaLocal

$manquants = @()

foreach ($service in $choisis) {
    Write-Host ""
    Write-Host "  $($service.Nom) — port $($service.Port)" -ForegroundColor White

    if (Test-PortEnEcoute -Port $service.Port) {
        if (Test-SanteService -Url $service.Sante) {
            Write-Succes "déjà démarré et en bonne santé"
            continue
        }
        $occupants = Get-ProcessusDuPort -Port $service.Port
        if ($occupants) {
            $noms = ($occupants | ForEach-Object { "$($_.Nom) (PID $($_.ProcessId))" }) -join ", "
            Write-Echec "le port est occupé par : $noms"
            Write-Alerte "Libérez-le (scripts\arreter-tout.ps1) avant de réessayer."
        } else {
            Write-Echec "le port est occupé par un processus inconnu"
        }
        $manquants += $service
        continue
    }

    $commande = Get-CommandeService -Service $service
    if (-not (Test-Path $commande.Fichier)) {
        Write-Echec "exécutable absent : $($commande.Fichier)"
        Write-Alerte "Lancez scripts\installer.ps1."
        $manquants += $service
        continue
    }

    $sortie  = Get-CheminJournal -Service $service
    $erreurs = Get-CheminJournal -Service $service -Erreurs
    Write-Etape "lancement, journal : journaux\$($service.Cle).log"

    $processus = Start-Process -FilePath $commande.Fichier `
        -ArgumentList $commande.Arguments `
        -WorkingDirectory $service.Dossier `
        -RedirectStandardOutput $sortie `
        -RedirectStandardError $erreurs `
        -WindowStyle Hidden -PassThru

    Set-Content -Path (Get-CheminPid -Service $service) `
        -Value $processus.Id -Encoding ascii

    if (Wait-SanteService -Service $service) {
        Write-Succes "en bonne santé ($($service.Sante))"
    } else {
        if ($service.Facultatif) {
            Write-Alerte "pas de réponse après $($service.Attente) s (service facultatif)"
        } else {
            Write-Echec "pas de réponse après $($service.Attente) s"
            Write-Alerte "Dernières lignes du journal :"
            if (Test-Path $erreurs) { Get-Content $erreurs -Tail 15 | ForEach-Object { Write-Host "      $_" -ForegroundColor DarkGray } }
            if (Test-Path $sortie)  { Get-Content $sortie  -Tail 15 | ForEach-Object { Write-Host "      $_" -ForegroundColor DarkGray } }
            $manquants += $service
        }
    }
}

Write-Host ""
if ($manquants.Count -gt 0) {
    Write-Echec ("Services indisponibles : " +
                 (($manquants | ForEach-Object { $_.Cle }) -join ", "))
    exit 1
}

Write-Titre "Adresses"
Write-Host "  Interface web .............. http://127.0.0.1:5173/"
Write-Host "  Plateforme (OpenAPI) ....... http://127.0.0.1:8000/docs"
Write-Host "  Station de Gafsa (WSDL) .... http://127.0.0.1:8081/ws/station.wsdl"
Write-Host "  Station de Sfax (OpenAPI) .. http://127.0.0.1:8082/docs"
Write-Host ""
Write-Succes "Tout est démarré. Arrêt : scripts\arreter-tout.ps1"
exit 0
