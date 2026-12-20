<#
.SYNOPSIS
    Exécute l'expérience comparative A/B : voyager sans puis avec LouageConnect.

.DESCRIPTION
    Les deux bras de l'expérience partent du même état initial et jouent les
    mêmes acteurs sur les mêmes services Web :

      * scénario A — le voyageur n'a que ce qu'une station publie, et
        enchaîne les segments au guichet, de proche en proche ;
      * scénario B — la plateforme compose l'itinéraire à partir des services
        Web des deux stations et engage les deux segments avant le départ.

    Aucune mesure n'est inventée : les chiffres comparés sont ceux des
    réponses réellement renvoyées par les stations et par la plateforme, et
    l'effort d'intégration est lu dans le journal technique de la plateforme.

    Sortie : simulateur\resultats\experience-ab-<horodatage>.json, avec une
    synthèse et le détail des voyages en CSV.

.PARAMETER Voyageurs
    Nombre de voyageurs joués dans chaque scénario (3 par défaut).

.PARAMETER DemandeLocale
    Passagers locaux qui se présentent à la correspondance pendant le trajet,
    et consomment donc des places dans les deux bras.

.PARAMETER Graines
    Graines du simulateur, séparées par des virgules. Chaque graine rejoue
    les deux scénarios depuis l'état initial ; les répétitions sont agrégées
    dans la synthèse, et chaque exécution reste lisible à part dans le JSON.
    La graine gouverne les choix du simulateur, jamais les réponses des
    services.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\experience-ab.ps1
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\experience-ab.ps1 -Voyageurs 5 -DemandeLocale 4
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\experience-ab.ps1 -Graines 20261205,20261206,20261207
#>
[CmdletBinding()]
param(
    [int]$Voyageurs = 3,
    [int]$DemandeLocale = 3,
    [string]$Graines = "20261205"
)

. "$PSScriptRoot\environnement.ps1"

Write-Titre "Expérience comparative A/B"

Initialize-Secrets

$absents = @()
foreach ($cle in @("gafsa", "sfax", "plateforme")) {
    $service = Get-ServiceLouage -Cle $cle
    if (-not (Test-SanteService -Url $service.Sante)) { $absents += $service.Nom }
}
if ($absents.Count -gt 0) {
    Write-Echec ("Services absents : " + ($absents -join ", "))
    Write-Alerte "Démarrez-les : scripts\demarrer-tout.ps1 -SansWeb"
    exit 1
}

Write-Alerte ("L'expérience réinitialise les trois services par leurs " +
              "propres opérations d'administration : l'état de démonstration " +
              "est rétabli, les réservations en cours sont perdues.")

$precedent = Get-Location
Set-Location $Racine
try {
    & $PythonPlateforme @("-m", "simulateur.experience_ab",
                          "--voyageurs", $Voyageurs,
                          "--demande-locale", $DemandeLocale,
                          "--graines", $Graines) | Out-Host
    $code = $LASTEXITCODE
} finally {
    Set-Location $precedent
}

Write-Host ""
if ($code -ne 0) {
    Write-Echec "L'expérience s'est arrêtée (code $code)."
    exit $code
}

$dossier = Join-Path $Racine "simulateur\resultats"
$dernier = Get-ChildItem $dossier -Filter "experience-ab-*.json" `
    -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($dernier) {
    $base = $dernier.BaseName
    Write-Succes "Rapport ... simulateur\resultats\$($dernier.Name)"
    foreach ($suffixe in @("synthese", "voyages")) {
        $csv = Join-Path $dossier "$base-$suffixe.csv"
        if (Test-Path $csv) {
            Write-Succes "CSV ....... simulateur\resultats\$base-$suffixe.csv"
        }
    }
}
exit 0
