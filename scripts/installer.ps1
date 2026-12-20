<#
.SYNOPSIS
    Installe les dépendances du projet, sans rien installer sur le système.

.DESCRIPTION
    Tout reste dans le dossier du projet :

      * un environnement virtuel Python par application
        (louage-connect\.venv et station-sfax\.venv) ;
      * les paquets npm de l'interface dans louage-web\node_modules ;
      * le JDK et Maven sont déjà portables dans tools\ : le script vérifie
        leur présence et ne modifie ni le PATH ni le registre.

    Aucun privilège administrateur n'est requis, aucune variable
    d'environnement de l'utilisateur ni du système n'est modifiée, et aucun
    service n'est enregistré. Seules des bibliothèques publiques et
    gratuites sont téléchargées depuis PyPI, npm et Maven Central.

.PARAMETER SansWeb
    N'installe pas les dépendances de l'interface web.

.PARAMETER Verifier
    Ne rien installer : seulement contrôler ce qui manque.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\installer.ps1
#>
[CmdletBinding()]
param(
    [switch]$SansWeb,
    [switch]$Verifier
)

. "$PSScriptRoot\environnement.ps1"

$probleme = $false

function Invoke-Externe {
    param([string]$Fichier, [string[]]$Arguments, [string]$Dossier,
          [string]$Libelle)
    Write-Etape $Libelle
    $precedent = Get-Location
    Set-Location $Dossier
    try {
        # La sortie du programme va directement à la console : sans
        # « Out-Host » elle deviendrait la valeur de retour de la fonction.
        & $Fichier @Arguments | Out-Host
        $code = $LASTEXITCODE
    } finally {
        Set-Location $precedent
    }
    if ($code -ne 0) {
        Write-Echec "$Libelle — code de sortie $code"
        return $false
    }
    Write-Succes $Libelle
    return $true
}

# --------------------------------------------------------------------------- #
Write-Titre "Outils attendus sur le poste"

Write-Host "  Système ............ $([System.Environment]::OSVersion.VersionString)"
Write-Host "  PowerShell ......... $($PSVersionTable.PSVersion)"

if (Test-Path $JavaHome) {
    # « --version » (et non « -version ») écrit sur la sortie standard :
    # rediriger stderr d'un programme natif est traité comme une erreur par
    # Windows PowerShell 5.1.
    $version = (& (Join-Path $JavaHome "bin\java.exe") --version |
                Select-Object -First 1)
    Write-Succes "JDK portable : $version"
} else {
    Write-Echec "JDK portable absent de $JavaHome"
    Write-Alerte ("Déposez un JDK 21 (par exemple Temurin, gratuit) dans " +
                  "tools\jdk-21.0.13.1+2, sans installation système.")
    $probleme = $true
}

if (Test-Path $Maven) {
    Write-Succes "Maven portable : $Maven"
} else {
    Write-Echec "Maven portable absent de $Maven"
    $probleme = $true
}

try {
    $python = Find-PythonSysteme
    $versionPython = (& $python --version)
    Write-Succes "Python : $versionPython ($python)"
} catch {
    Write-Echec $_.Exception.Message
    Write-Alerte "Python 3.11 ou plus récent est nécessaire."
    $probleme = $true
}

if (-not $SansWeb) {
    try {
        $npm = Find-Npm
        Write-Succes "npm : $(& $npm --version) ($npm)"
    } catch {
        Write-Echec $_.Exception.Message
        $probleme = $true
    }
}

if ($probleme) {
    Write-Host ""
    Write-Echec "Outils manquants : installation interrompue."
    exit 1
}

if ($Verifier) {
    Write-Titre "Dépendances déjà installées ?"
    foreach ($couple in @(@{N = "plateforme"; P = $PythonPlateforme},
                          @{N = "station de Sfax"; P = $PythonSfax})) {
        if (Test-Path $couple.P) { Write-Succes "$($couple.N) : .venv présent" }
        else { Write-Alerte "$($couple.N) : .venv absent" }
    }
    if (Test-Path (Join-Path $DossierWeb "node_modules")) {
        Write-Succes "interface web : node_modules présent"
    } else {
        Write-Alerte "interface web : node_modules absent"
    }
    exit 0
}

# --------------------------------------------------------------------------- #
Write-Titre "Environnements virtuels Python"

$applications = @(
    @{ Nom = "plateforme LouageConnect"; Dossier = $DossierPlateforme
       Python = $PythonPlateforme },
    @{ Nom = "station de Sfax"; Dossier = $DossierSfax; Python = $PythonSfax }
)

foreach ($application in $applications) {
    $venv = Join-Path $application.Dossier ".venv"
    if (-not (Test-Path $application.Python)) {
        Write-Etape "création de $venv"
        & $python -m venv $venv
        if ($LASTEXITCODE -ne 0) {
            Write-Echec "création de l'environnement de $($application.Nom)"
            exit 1
        }
    } else {
        Write-Etape "$($application.Nom) : environnement déjà présent"
    }
    if (-not (Invoke-Externe -Fichier $application.Python `
            -Arguments @("-m", "pip", "install", "--quiet", "--upgrade", "pip") `
            -Dossier $application.Dossier `
            -Libelle "$($application.Nom) : mise à jour de pip")) { exit 1 }
    if (-not (Invoke-Externe -Fichier $application.Python `
            -Arguments @("-m", "pip", "install", "--quiet", "-r", "requirements.txt") `
            -Dossier $application.Dossier `
            -Libelle "$($application.Nom) : dépendances")) { exit 1 }
}

# --------------------------------------------------------------------------- #
Write-Titre "Dépendances Java de la station de Gafsa"

Initialize-JavaLocal
if (-not (Invoke-Externe -Fichier $Maven `
        -Arguments @("-B", "-DskipTests", "dependency:go-offline") `
        -Dossier $DossierGafsa `
        -Libelle "téléchargement des dépendances Maven")) {
    Write-Alerte ("Le téléchargement a échoué ; « mvn spring-boot:run » le " +
                  "refera au premier démarrage.")
}

# --------------------------------------------------------------------------- #
if (-not $SansWeb) {
    Write-Titre "Interface web"
    $npm = Find-Npm
    $commande = "install"
    if (Test-Path (Join-Path $DossierWeb "package-lock.json")) { $commande = "ci" }
    if (-not (Invoke-Externe -Fichier $npm -Arguments @($commande) `
            -Dossier $DossierWeb -Libelle "npm $commande")) { exit 1 }
}

# --------------------------------------------------------------------------- #
Write-Titre "Secrets"
if (Test-Path (Join-Path $PSScriptRoot "secrets.ps1")) {
    Write-Succes "scripts\secrets.ps1 est en place."
} else {
    Write-Alerte ("Pas de scripts\secrets.ps1 : copiez " +
                  "scripts\secrets.exemple.ps1 et remplacez les valeurs.")
    Write-Host ("      Sans ce fichier, les applications utilisent leurs " +
                "valeurs de développement,") -ForegroundColor DarkGray
    Write-Host ("      acceptables tant que les services n'écoutent que sur " +
                "127.0.0.1.") -ForegroundColor DarkGray
}

Initialize-Journaux
Write-Host ""
Write-Succes "Installation terminée. Démarrage : scripts\demarrer-tout.ps1"
exit 0
