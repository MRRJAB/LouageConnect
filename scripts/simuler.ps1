<#
.SYNOPSIS
    Lance le simulateur de trafic sur les services Web réellement démarrés.

.DESCRIPTION
    Le simulateur ne fabrique aucune donnée : il joue des voyageurs, des
    agents et des départs en appelant les vrais services Web — SOAP pour
    Gafsa, REST pour Sfax, l'API de la plateforme pour les réservations en
    ligne. Les seuils métier qu'il respecte (quota en ligne, occupation
    minimale pour un départ forcé) sont lus dans les règles publiées par
    chaque station, jamais devinés.

    Pour que les délais métier d'une journée tiennent en quelques minutes,
    le simulateur pilote l'horloge simulée des trois services, puis la
    remet à l'heure réelle en terminant.

    Les résultats sont écrits dans simulateur\resultats\ : un JSON complet
    et un CSV par pas de temps.

.PARAMETER Profil
    Profil de fréquentation : journee-normale, heure-pointe, forte-demande,
    faible-demande ou plat. Le profil fixe la part de demande en ligne et
    module les arrivées selon l'heure simulée.

.PARAMETER Mode
    automatique (défaut) ou manuel : en manuel, l'opérateur avance pas à pas.

.PARAMETER Duree
    Durée simulée, en minutes (240 par défaut).

.PARAMETER Pas
    Durée d'un pas de simulation, en minutes.

.PARAMETER Vitesse
    Vitesse du temps simulé, propagée à l'horloge des trois services.

.PARAMETER Arrivees
    Nombre de voyageurs arrivant par pas, avant application du profil.

.PARAMETER Voyageurs
    Nombre total de voyageurs à produire ; la simulation s'arrête quand il
    est atteint. 0 (défaut) : pas de limite, seule la durée compte.

.PARAMETER PartPresentation
    Part des voyages suivis d'un check-in ; le reste se partage entre
    annulations et absences.

.PARAMETER PartAnnulation
    Part des voyages annulés par le voyageur.

.PARAMETER Concurrence
    Réservations simultanées sur une même liaison à chaque pas (0 : aucune).

.PARAMETER PanneStation
    gafsa ou sfax : la station est réellement arrêtée pendant la simulation,
    par les scripts du projet, puis relancée.

.PARAMETER PanneDebut
    Numéro du pas où la panne commence.

.PARAMETER PanneDuree
    Durée de la panne, en pas de simulation.

.PARAMETER PartEnLigne
    Proportion de voyageurs qui réservent par la plateforme (0 à 1).

.PARAMETER Patience
    Minutes qu'un voyageur accepte d'attendre avant qu'un départ soit forcé.

.PARAMETER Graine
    Graine du générateur aléatoire : une même graine rejoue la même journée.

.PARAMETER SansReinitialisation
    Ne remet pas les stations à leur état de démonstration avant de commencer.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\simuler.ps1
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\simuler.ps1 -Duree 480 -Arrivees 6 -PartEnLigne 0.5
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\simuler.ps1 -Profil heure-pointe -Concurrence 3
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\simuler.ps1 -PanneStation sfax -PanneDebut 3 -PanneDuree 2
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\simuler.ps1 -Mode manuel -Pas 30
#>
[CmdletBinding()]
param(
    [ValidateSet("journee-normale", "heure-pointe", "forte-demande",
                 "faible-demande", "plat")]
    [string]$Profil = "journee-normale",
    [ValidateSet("automatique", "manuel")]
    [string]$Mode = "automatique",
    [int]$Duree = 240,
    [int]$Pas = 20,
    [double]$Vitesse = 1.0,
    [int]$Arrivees = 4,
    [int]$Voyageurs = 0,
    [double]$PartEnLigne = 0.35,
    [double]$PartPresentation = 0.7,
    [double]$PartAnnulation = 0.1,
    [int]$Concurrence = 0,
    [ValidateSet("gafsa", "sfax")]
    [string]$PanneStation = "",
    [int]$PanneDebut = 3,
    [int]$PanneDuree = 2,
    [int]$Patience = 45,
    [int]$Graine = 20261205,
    [switch]$SansReinitialisation
)

. "$PSScriptRoot\environnement.ps1"

Write-Titre "Simulation de trafic"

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

# Un nombre décimal s'écrit avec un point pour Python, quelle que soit la
# culture de la session PowerShell qui lance le script.
function Format-Decimal([double]$valeur) {
    return $valeur.ToString([System.Globalization.CultureInfo]::InvariantCulture)
}

$arguments = @("-m", "simulateur.simulation",
               "--profil", $Profil,
               "--mode", $Mode,
               "--duree", $Duree, "--pas", $Pas,
               "--vitesse", (Format-Decimal $Vitesse),
               "--arrivees", $Arrivees,
               "--part-en-ligne", (Format-Decimal $PartEnLigne),
               "--part-presentation", (Format-Decimal $PartPresentation),
               "--part-annulation", (Format-Decimal $PartAnnulation),
               "--concurrence", $Concurrence,
               "--patience", $Patience,
               "--graine", $Graine)
if ($Voyageurs -gt 0) { $arguments += @("--voyageurs", $Voyageurs) }
if ($PanneStation) {
    $arguments += @("--panne-station", $PanneStation,
                    "--panne-debut", $PanneDebut,
                    "--panne-duree", $PanneDuree)
}
if ($SansReinitialisation) { $arguments += "--sans-reinitialisation" }

Write-Etape ("profil $Profil, mode $Mode : $Duree min par pas de $Pas min, " +
             "$Arrivees arrivées par pas, " +
             "$([math]::Round($PartEnLigne * 100)) % en ligne")
if ($Concurrence -gt 0) {
    Write-Etape "$Concurrence réservations simultanées à chaque pas"
}
if ($PanneStation) {
    Write-Alerte ("La station « $PanneStation » sera réellement arrêtée au " +
                  "pas $PanneDebut pendant $PanneDuree pas, puis relancée.")
}

$precedent = Get-Location
Set-Location $Racine
try {
    & $PythonPlateforme @arguments | Out-Host
    $code = $LASTEXITCODE
} finally {
    Set-Location $precedent
}

Write-Host ""
if ($code -ne 0) {
    Write-Echec "La simulation s'est arrêtée (code $code)."
    Write-Alerte ("Vérifiez l'horloge des services : " +
                  "scripts\etat.ps1 doit afficher le mode REEL.")
    exit $code
}

$dernier = Get-ChildItem (Join-Path $Racine "simulateur\resultats") `
    -Filter "simulation-*.json" -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($dernier) {
    Write-Succes "Résultats : simulateur\resultats\$($dernier.Name)"
}
Write-Succes "Simulation terminée. État des services : scripts\etat.ps1"
exit 0
