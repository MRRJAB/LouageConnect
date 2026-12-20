<#
.SYNOPSIS
    Exécute les quatre suites de tests du projet et récapitule les résultats.

.DESCRIPTION
    Les suites, dans l'ordre :

      1. station de Gafsa  — JUnit : cycle de vie métier et véritables
         enveloppes SOAP envoyées sur HTTP à une instance de test ;
      2. station de Sfax   — pytest : règles métier et API REST ;
      3. plateforme        — pytest : adaptateurs, graphe, Saga, sécurité ;
      4. intégration       — pytest : les trois services réellement démarrés,
         contrats publiés, concurrence, événements et pannes injectées.

    Les trois premières suites sont autonomes et utilisent leurs propres
    bases temporaires. La quatrième exige que les services tournent : elle
    est ignorée, avec un message, s'ils ne répondent pas — jamais déclarée
    en succès par défaut.

.PARAMETER Seulement
    Une ou plusieurs suites : gafsa, sfax, plateforme, integration.
    Plusieurs valeurs se séparent par une virgule : -Seulement sfax,plateforme

.PARAMETER SansLent
    Écarte les tests marqués « lent » et « panne » (la suite d'intégration
    passe alors de quelques minutes à moins d'une minute).

.PARAMETER Demarrer
    Démarre les services manquants avant la suite d'intégration.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\tester-tout.ps1
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\tester-tout.ps1 -Seulement integration -SansLent
#>
[CmdletBinding()]
param(
    [string[]]$Seulement,
    [switch]$SansLent,
    [switch]$Demarrer
)

. "$PSScriptRoot\environnement.ps1"

$connues = @("gafsa", "sfax", "plateforme", "integration")
$suites = $connues
if ($Seulement) {
    $suites = Split-ClesLouage -Valeurs $Seulement -Permises $connues
}

Initialize-Secrets
$resultats = @()
$debutTotal = Get-Date

function Invoke-Suite {
    param([string]$Nom, [string]$Fichier, [string[]]$Arguments,
          [string]$Dossier)
    Write-Titre "Tests — $Nom"
    $debut = Get-Date
    $precedent = Get-Location
    Set-Location $Dossier
    try {
        & $Fichier @Arguments | Out-Host
        $code = $LASTEXITCODE
    } finally {
        Set-Location $precedent
    }
    $duree = [math]::Round(((Get-Date) - $debut).TotalSeconds, 1)
    if ($code -eq 0) { Write-Succes "$Nom : succès en $duree s" }
    else { Write-Echec "$Nom : échec (code $code) après $duree s" }
    return [pscustomobject]@{ Suite = $Nom; Code = $code; Duree = $duree }
}

# --------------------------------------------------------------------------- #
if ($suites -contains "gafsa") {
    Initialize-JavaLocal
    # La station peut rester démarrée : les tests JUnit prennent un port
    # aléatoire et leur propre base dans target\test-data.
    $resultats += Invoke-Suite -Nom "station de Gafsa (JUnit)" `
        -Fichier $Maven -Arguments @("-B", "test") -Dossier $DossierGafsa
}

if ($suites -contains "sfax") {
    if (-not (Test-Path $PythonSfax)) {
        Write-Echec "Environnement Python de Sfax absent : scripts\installer.ps1"
        exit 1
    }
    $resultats += Invoke-Suite -Nom "station de Sfax (pytest)" `
        -Fichier $PythonSfax -Arguments @("-m", "pytest", "-q", "tests") `
        -Dossier $DossierSfax
}

if ($suites -contains "plateforme") {
    if (-not (Test-Path $PythonPlateforme)) {
        Write-Echec "Environnement Python de la plateforme absent : scripts\installer.ps1"
        exit 1
    }
    $resultats += Invoke-Suite -Nom "plateforme (pytest)" `
        -Fichier $PythonPlateforme -Arguments @("-m", "pytest", "-q") `
        -Dossier $DossierPlateforme
}

# --------------------------------------------------------------------------- #
if ($suites -contains "integration") {
    $aDemarrer = @()
    foreach ($cle in @("gafsa", "sfax", "plateforme")) {
        $service = Get-ServiceLouage -Cle $cle
        if (-not (Test-SanteService -Url $service.Sante)) { $aDemarrer += $cle }
    }

    if ($aDemarrer.Count -gt 0 -and $Demarrer) {
        Write-Titre "Démarrage des services manquants"
        & (Join-Path $PSScriptRoot "demarrer-tout.ps1") -Seulement $aDemarrer |
            Out-Host
        $aDemarrer = @()
        foreach ($cle in @("gafsa", "sfax", "plateforme")) {
            $service = Get-ServiceLouage -Cle $cle
            if (-not (Test-SanteService -Url $service.Sante)) { $aDemarrer += $cle }
        }
    }

    if ($aDemarrer.Count -gt 0) {
        Write-Titre "Tests — intégration"
        Write-Echec ("Services absents : " + ($aDemarrer -join ", "))
        Write-Alerte ("Démarrez-les (scripts\demarrer-tout.ps1 -SansWeb) ou " +
                      "relancez avec -Demarrer. La suite d'intégration " +
                      "n'est pas exécutée : elle ne doit jamais passer sans " +
                      "ses cibles.")
        $resultats += [pscustomobject]@{
            Suite = "intégration (pytest)"; Code = 2; Duree = 0 }
    } else {
        $arguments = @("-m", "pytest", "-q")
        if ($SansLent) { $arguments += @("-m", "not lent and not panne") }
        $resultats += Invoke-Suite -Nom "intégration (pytest)" `
            -Fichier $PythonPlateforme -Arguments $arguments -Dossier $Racine
    }
}

# --------------------------------------------------------------------------- #
Write-Titre "Récapitulatif"
$resultats | ForEach-Object {
    $etat = "succès"
    if ($_.Code -eq 2) { $etat = "non exécutée" }
    elseif ($_.Code -ne 0) { $etat = "ÉCHEC" }
    Write-Host ("  {0,-26} {1,-13} {2,7} s" -f $_.Suite, $etat, $_.Duree)
}
$total = [math]::Round(((Get-Date) - $debutTotal).TotalSeconds, 1)
Write-Host ""
Write-Host "  Durée totale : $total s"

$echecs = @($resultats | Where-Object { $_.Code -ne 0 })
if ($echecs.Count -gt 0) {
    Write-Echec ("Suites en échec ou non exécutées : " +
                 (($echecs | ForEach-Object { $_.Suite }) -join ", "))
    exit 1
}
Write-Succes "Toutes les suites sont passées."
exit 0
