<#
    Chemins, services et fonctions partagés par tous les scripts de
    LouageConnect. Ce fichier ne démarre rien : il se dot-source.

        . "$PSScriptRoot\environnement.ps1"

    Aucun secret n'est écrit ici. Les secrets se déclarent dans
    « scripts\secrets.ps1 » (copie de secrets.exemple.ps1, non versionnée),
    qui pose des variables d'environnement lues par les trois applications.
    Sans ce fichier, chaque application retombe sur ses valeurs de
    développement, qui ne valent que pour ce poste : tous les services
    n'écoutent que sur 127.0.0.1 et ne sont jamais exposés au réseau.
#>

$ErrorActionPreference = "Stop"
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    $OutputEncoding = [System.Text.Encoding]::UTF8
} catch { }

# --------------------------------------------------------------------------- #
# Arborescence
# --------------------------------------------------------------------------- #
$Racine           = Split-Path -Parent $PSScriptRoot
$Outils           = Join-Path $Racine "tools"
$JavaHome         = Join-Path $Outils "jdk-21.0.13.1+2"
$Maven            = Join-Path $Outils "apache-maven-3.9.9\bin\mvn.cmd"
$Donnees          = Join-Path $Racine "data"
$Journaux         = Join-Path $Racine "journaux"

$DossierGafsa      = Join-Path $Racine "station-gafsa"
$DossierSfax       = Join-Path $Racine "station-sfax"
$DossierPlateforme = Join-Path $Racine "louage-connect"
$DossierWeb        = Join-Path $Racine "louage-web"

$PythonPlateforme = Join-Path $DossierPlateforme ".venv\Scripts\python.exe"
$PythonSfax       = Join-Path $DossierSfax ".venv\Scripts\python.exe"

# --------------------------------------------------------------------------- #
# Description des services
# --------------------------------------------------------------------------- #
# Ordre de démarrage : les deux stations d'abord — elles sont autonomes —
# puis la plateforme qui les consomme, puis l'interface du navigateur.
$Services = @(
    @{
        Cle = "gafsa"
        Nom = "Station de Gafsa — services SOAP"
        Port = 8081
        Sante = "http://127.0.0.1:8081/agent/sante"
        Dossier = $DossierGafsa
        Attente = 240
        Facultatif = $false
    },
    @{
        Cle = "sfax"
        Nom = "Station de Sfax — services REST"
        Port = 8082
        Sante = "http://127.0.0.1:8082/sante"
        Dossier = $DossierSfax
        Attente = 60
        Facultatif = $false
    },
    @{
        Cle = "plateforme"
        Nom = "Plateforme LouageConnect"
        Port = 8000
        Sante = "http://127.0.0.1:8000/sante"
        Dossier = $DossierPlateforme
        Attente = 60
        Facultatif = $false
    },
    @{
        Cle = "web"
        Nom = "Interface web (Vite)"
        Port = 5173
        Sante = "http://127.0.0.1:5173/"
        Dossier = $DossierWeb
        Attente = 90
        Facultatif = $true
    }
)

function Split-ClesLouage {
    <#
        Découpe une liste de clés passée en argument. Avec
        « powershell -File », tout argument arrive sous forme de chaîne :
        « -Seulement sfax,plateforme » est reçu comme une seule valeur. Cette
        fonction accepte donc indifféremment les virgules, les
        points-virgules et les espaces, et refuse une clé inconnue au lieu
        de l'ignorer en silence.
    #>
    param([string[]]$Valeurs, [string[]]$Permises)
    $resultat = @()
    foreach ($valeur in $Valeurs) {
        foreach ($morceau in ($valeur -split "[,;\s]+")) {
            $cle = $morceau.Trim().ToLower()
            if (-not $cle) { continue }
            if ($Permises -and ($Permises -notcontains $cle)) {
                throw ("Valeur inconnue : « $cle » (attendues : " +
                       ($Permises -join ", ") + ")")
            }
            $resultat += $cle
        }
    }
    return ,$resultat
}

function Get-ServiceLouage {
    param([Parameter(Mandatory = $true)][string]$Cle)
    $trouve = $Services | Where-Object { $_.Cle -eq $Cle }
    if (-not $trouve) {
        throw "Service inconnu : $Cle (attendus : $(($Services | ForEach-Object { $_.Cle }) -join ', '))"
    }
    return $trouve
}

# Ligne de commande de chaque service, résolue au dernier moment : la
# commande du front dépend de l'emplacement de npm sur le poste.
function Get-CommandeService {
    param([Parameter(Mandatory = $true)]$Service)
    switch ($Service.Cle) {
        "gafsa" {
            return @{ Fichier = $Maven; Arguments = @("-B", "spring-boot:run") }
        }
        "sfax" {
            return @{ Fichier = $PythonSfax
                      Arguments = @("-m", "uvicorn", "app.main:app",
                                    "--host", "127.0.0.1", "--port", "8082",
                                    "--log-level", "info") }
        }
        "plateforme" {
            return @{ Fichier = $PythonPlateforme
                      Arguments = @("-m", "uvicorn", "app.main:app",
                                    "--host", "127.0.0.1", "--port", "8000",
                                    "--log-level", "info") }
        }
        "web" {
            return @{ Fichier = (Find-Npm); Arguments = @("run", "dev") }
        }
    }
    throw "Pas de commande définie pour $($Service.Cle)."
}

# --------------------------------------------------------------------------- #
# Affichage
# --------------------------------------------------------------------------- #
function Write-Titre {
    param([string]$Texte)
    Write-Host ""
    Write-Host ("=" * 74) -ForegroundColor DarkCyan
    Write-Host "  $Texte" -ForegroundColor Cyan
    Write-Host ("=" * 74) -ForegroundColor DarkCyan
}

function Write-Etape  { param([string]$T) Write-Host "  -> $T" -ForegroundColor Gray }
function Write-Succes { param([string]$T) Write-Host "  [OK]    $T" -ForegroundColor Green }
function Write-Alerte { param([string]$T) Write-Host "  [!]     $T" -ForegroundColor Yellow }
function Write-Echec  { param([string]$T) Write-Host "  [ECHEC] $T" -ForegroundColor Red }

# --------------------------------------------------------------------------- #
# Outils du poste
# --------------------------------------------------------------------------- #
function Find-Npm {
    $npm = Get-Command "npm.cmd" -ErrorAction SilentlyContinue
    if (-not $npm) { $npm = Get-Command "npm" -ErrorAction SilentlyContinue }
    if (-not $npm) {
        throw "npm est introuvable. Node.js est nécessaire pour l'interface web."
    }
    return $npm.Source
}

function Find-PythonSysteme {
    # Seulement pour créer les environnements virtuels : ensuite chaque
    # application n'utilise plus que son propre .venv.
    foreach ($candidat in @("python.exe", "python3.exe")) {
        $trouve = Get-Command $candidat -ErrorAction SilentlyContinue
        if ($trouve) { return $trouve.Source }
    }
    $lanceur = Get-Command "py.exe" -ErrorAction SilentlyContinue
    if ($lanceur) { return $lanceur.Source }
    throw "Aucun interpréteur Python trouvé dans le PATH."
}

function Initialize-JavaLocal {
    # Le JDK et Maven vivent dans tools\ : rien n'est installé sur le système
    # et le PATH de l'utilisateur n'est pas modifié.
    if (-not (Test-Path $JavaHome)) {
        throw "JDK portable absent : $JavaHome. Lancez d'abord scripts\installer.ps1."
    }
    $env:JAVA_HOME = $JavaHome
}

# --------------------------------------------------------------------------- #
# Secrets
# --------------------------------------------------------------------------- #
function Initialize-Secrets {
    $fichier = Join-Path $PSScriptRoot "secrets.ps1"
    if (Test-Path $fichier) {
        . $fichier
        Write-Etape "Secrets chargés depuis scripts\secrets.ps1"
    } else {
        Write-Alerte ("Pas de scripts\secrets.ps1 : les valeurs de " +
                      "développement des applications sont utilisées " +
                      "(poste local uniquement).")
    }
}

# --------------------------------------------------------------------------- #
# État des services
# --------------------------------------------------------------------------- #
function Test-PortEnEcoute {
    param([Parameter(Mandatory = $true)][int]$Port,
          [int]$DelaiMs = 400)
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $essai = $client.BeginConnect("127.0.0.1", $Port, $null, $null)
        if (-not $essai.AsyncWaitHandle.WaitOne($DelaiMs, $false)) { return $false }
        $client.EndConnect($essai)
        return $true
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

function Get-ProcessusDuPort {
    param([Parameter(Mandatory = $true)][int]$Port)
    $identifiants = @()
    try {
        $identifiants = Get-NetTCPConnection -LocalPort $Port -State Listen `
                            -ErrorAction Stop |
                        Select-Object -ExpandProperty OwningProcess -Unique
    } catch {
        # Repli si le module réseau n'est pas disponible.
        $lignes = netstat -ano -p TCP | Select-String ":$Port\s" |
                  Select-String "LISTENING"
        foreach ($ligne in $lignes) {
            $champs = ($ligne.ToString().Trim() -split "\s+")
            $identifiants += [int]$champs[-1]
        }
        $identifiants = $identifiants | Select-Object -Unique
    }
    $resultat = @()
    foreach ($id in $identifiants) {
        if (-not $id -or $id -eq 0) { continue }
        $details = Get-CimInstance Win32_Process -Filter "ProcessId = $id" `
                       -ErrorAction SilentlyContinue
        if ($details) {
            $resultat += [pscustomobject]@{
                ProcessId = [int]$id
                Nom = $details.Name
                Ligne = $details.CommandLine
                DuProjet = ($details.CommandLine -and
                            $details.CommandLine.Contains($Racine))
            }
        }
    }
    return $resultat
}

function Test-SanteService {
    param([Parameter(Mandatory = $true)][string]$Url, [int]$Delai = 5)
    try {
        $reponse = Invoke-WebRequest -Uri $Url -TimeoutSec $Delai -UseBasicParsing
        return ($reponse.StatusCode -eq 200)
    } catch {
        return $false
    }
}

function Wait-SanteService {
    param([Parameter(Mandatory = $true)]$Service,
          [int]$Secondes = 0)
    if ($Secondes -le 0) { $Secondes = $Service.Attente }
    $limite = (Get-Date).AddSeconds($Secondes)
    while ((Get-Date) -lt $limite) {
        if (Test-SanteService -Url $Service.Sante) { return $true }
        Start-Sleep -Milliseconds 700
    }
    return $false
}

# --------------------------------------------------------------------------- #
# Journaux et identifiants de processus
# --------------------------------------------------------------------------- #
function Initialize-Journaux {
    if (-not (Test-Path $Journaux)) {
        New-Item -ItemType Directory -Path $Journaux | Out-Null
    }
    if (-not (Test-Path $Donnees)) {
        New-Item -ItemType Directory -Path $Donnees | Out-Null
    }
}

function Get-CheminPid {
    param([Parameter(Mandatory = $true)]$Service)
    return (Join-Path $Journaux "$($Service.Cle).pid")
}

function Get-CheminJournal {
    param([Parameter(Mandatory = $true)]$Service, [switch]$Erreurs)
    if ($Erreurs) { return (Join-Path $Journaux "$($Service.Cle).err.log") }
    return (Join-Path $Journaux "$($Service.Cle).log")
}
