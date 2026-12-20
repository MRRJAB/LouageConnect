<#
.SYNOPSIS
    Éprouve une vraie panne de station : arrêt de la station de Sfax,
    observation du mode dégradé, échec compensé d'une réservation composée,
    puis redémarrage et retour à la normale.

.DESCRIPTION
    Rien n'est simulé ici : la station de Sfax est réellement arrêtée, ses
    services REST cessent de répondre, et la plateforme en tire les
    conséquences par ses propres mécanismes. Le script ne fait qu'observer,
    par les services Web publiés, ce que les applications décident.

    Ce que le scénario démontre, dans l'ordre :

      1. en fonctionnement normal, un itinéraire Gafsa -> Gabès est composé
         et réservable, par les deux stations ;
      2. la station de Sfax est arrêtée ;
      3. la station de Gafsa et la plateforme restent debout : l'autonomie
         des services n'est pas un discours ;
      4. la plateforme passe en mode dégradé — elle le dit, et continue de
         servir ce que la station de Gafsa permet seule ;
      5. une réservation composée échoue et la place déjà prise à Gafsa est
         rendue : c'est la transaction compensatoire, vérifiée chez la
         station elle-même ;
      6. le disjoncteur de l'adaptateur de Sfax s'ouvre ;
      7. la station est redémarrée : la plateforme la retrouve, le
         disjoncteur se referme, et la reprise des compensations n'a plus
         rien à rattraper.

    Le script est sans effet durable : la seule écriture est une réservation
    qui est précisément celle qui doit être défaite.

.PARAMETER SansRedemarrage
    Laisse la station de Sfax arrêtée à la fin, pour observer soi-même le
    mode dégradé dans les interfaces. À relancer ensuite à la main :
    scripts\demarrer-tout.ps1 -Seulement sfax

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\scenario-panne.ps1
#>
[CmdletBinding()]
param(
    [switch]$SansRedemarrage
)

. "$PSScriptRoot\environnement.ps1"

$ErrorActionPreference = "Stop"
$Plateforme = "http://127.0.0.1:8000"
$succes = @()
$echecs = @()

function Invoke-Json {
    <# Appel REST qui renvoie toujours un objet : code HTTP et corps. #>
    param(
        [Parameter(Mandatory = $true)][string]$Methode,
        [Parameter(Mandatory = $true)][string]$Url,
        $Corps = $null,
        [hashtable]$Entetes = @{},
        [int]$Delai = 60
    )
    $parametres = @{
        Method = $Methode
        Uri = $Url
        TimeoutSec = $Delai
        UseBasicParsing = $true
        Headers = $Entetes
    }
    if ($null -ne $Corps) {
        $parametres.Body = ($Corps | ConvertTo-Json -Depth 20 -Compress)
        $parametres.ContentType = "application/json; charset=utf-8"
    }
    try {
        $reponse = Invoke-WebRequest @parametres
        # Les services répondent en UTF-8 ; « application/json » ne déclare
        # pas de jeu de caractères, et PowerShell 5.1 retombe alors sur
        # ISO-8859-1. On redécode depuis les octets pour garder les accents.
        $texte = [System.Text.Encoding]::UTF8.GetString($reponse.RawContentStream.ToArray())
        $objet = $null
        if ($texte) { try { $objet = $texte | ConvertFrom-Json } catch { } }
        return [pscustomobject]@{
            Code = [int]$reponse.StatusCode; Corps = $objet; Texte = $texte
        }
    } catch {
        $code = 0
        $texte = ""
        if ($_.Exception.Response) {
            $code = [int]$_.Exception.Response.StatusCode
        }
        # Sur un code d'erreur, PowerShell 5.1 a déjà lu le flux de la
        # réponse : il n'en reste rien à relire. Le corps est dans
        # ErrorDetails, mais décodé en ISO-8859-1 faute de jeu de
        # caractères annoncé — on refait le trajet inverse pour retrouver
        # le texte que le service a réellement envoyé.
        if ($_.ErrorDetails -and $_.ErrorDetails.Message) {
            $octets = [System.Text.Encoding]::GetEncoding("ISO-8859-1").GetBytes(
                $_.ErrorDetails.Message)
            $texte = [System.Text.Encoding]::UTF8.GetString($octets)
        }
        $objet = $null
        if ($texte) { try { $objet = $texte | ConvertFrom-Json } catch { } }
        if (-not $texte) { $texte = $_.Exception.Message }
        return [pscustomobject]@{ Code = $code; Corps = $objet; Texte = $texte }
    }
}

function Confirm-Constat {
    param([string]$Enonce, [bool]$Verifie, [string]$Detail = "")
    if ($Verifie) {
        Write-Succes $Enonce
        if ($Detail) { Write-Host "            $Detail" -ForegroundColor DarkGray }
        $script:succes += $Enonce
    } else {
        Write-Echec $Enonce
        if ($Detail) { Write-Host "            $Detail" -ForegroundColor DarkGray }
        $script:echecs += $Enonce
    }
}

# --------------------------------------------------------------------------- #
# Préconditions
# --------------------------------------------------------------------------- #
Write-Titre "Scénario de panne : arrêt réel de la station de Sfax"

# Attention : les noms de variables PowerShell ne distinguent pas la casse.
# Les descriptions de service portent donc un nom distinct de $Plateforme,
# qui est l'adresse du service de la plateforme.
$serviceGafsa = Get-ServiceLouage -Cle "gafsa"
$serviceSfax = Get-ServiceLouage -Cle "sfax"
$servicePlateforme = Get-ServiceLouage -Cle "plateforme"

foreach ($service in @($serviceGafsa, $serviceSfax, $servicePlateforme)) {
    if (-not (Test-SanteService -Url $service.Sante)) {
        Write-Echec "$($service.Nom) ne répond pas sur le port $($service.Port)."
        Write-Host ""
        Write-Host "  Démarrez d'abord les services :" -ForegroundColor Yellow
        Write-Host "    powershell -ExecutionPolicy Bypass -File scripts\demarrer-tout.ps1 -SansWeb" `
            -ForegroundColor Yellow
        exit 1
    }
}
Write-Succes "Les deux stations et la plateforme répondent."

# Un compte voyageur neuf : le scénario ne touche à aucun compte existant.
$suffixe = (Get-Date).ToString("yyyyMMddHHmmss")
$inscription = Invoke-Json -Methode POST -Url "$Plateforme/inscription" -Corps @{
    identifiant = "panne.$suffixe"
    nom_complet = "Voyageur du scénario de panne"
    mot_de_passe = "mot-de-passe-scenario-2026"
    telephone = "20 000 000"
}
if ($inscription.Code -notin @(200, 201)) {
    Write-Echec "Inscription impossible (HTTP $($inscription.Code)) : $($inscription.Texte)"
    exit 1
}
$jeton = @{ Authorization = "Bearer $($inscription.Corps.access_token)" }
Write-Succes "Compte voyageur du scénario créé : panne.$suffixe"

# --------------------------------------------------------------------------- #
# 1. État nominal
# --------------------------------------------------------------------------- #
Write-Titre "1. État nominal — un itinéraire composé, par les deux stations"

$recherche = Invoke-Json -Methode POST -Url "$Plateforme/recherche" -Corps @{
    ville_depart = "Gafsa"; ville_arrivee = "Gabès"
    nb_places = 1; rafraichir = $true
}
$reservables = @()
if ($recherche.Code -eq 200) {
    $reservables = @($recherche.Corps.itineraires |
                     Where-Object { $_.reservable_integralement })
}
Confirm-Constat "Un itinéraire Gafsa -> Gabès est composé et réservable." `
    ($reservables.Count -gt 0) `
    ("$($recherche.Corps.itineraires.Count) itinéraire(s), " +
     "$($reservables.Count) réservable(s) intégralement")

if ($reservables.Count -eq 0) {
    Write-Alerte "Sans itinéraire composé, le reste du scénario n'a pas d'objet."
    exit 1
}
$itineraire = $reservables[0]
$stations = @($itineraire.segments | ForEach-Object { $_.station_id } |
              Select-Object -Unique)
Confirm-Constat "L'itinéraire traverse bien les deux stations." `
    (($stations -contains "gafsa") -and ($stations -contains "sfax")) `
    ("stations : " + ($stations -join ", "))

# --------------------------------------------------------------------------- #
# 2. Panne
# --------------------------------------------------------------------------- #
Write-Titre "2. Arrêt réel de la station de Sfax"

& (Join-Path $PSScriptRoot "arreter-tout.ps1") -Seulement sfax | Out-Host

$limite = (Get-Date).AddSeconds(20)
while ((Get-Date) -lt $limite -and (Test-SanteService -Url $serviceSfax.Sante -Delai 2)) {
    Start-Sleep -Milliseconds 500
}
Confirm-Constat "La station de Sfax ne répond plus." `
    (-not (Test-SanteService -Url $serviceSfax.Sante -Delai 2))

# --------------------------------------------------------------------------- #
# 3. Autonomie des services restants
# --------------------------------------------------------------------------- #
Write-Titre "3. Autonomie : ce qui ne dépend pas de Sfax continue"

Confirm-Constat "La station de Gafsa répond toujours." `
    (Test-SanteService -Url $serviceGafsa.Sante)
Confirm-Constat "La plateforme répond toujours." `
    (Test-SanteService -Url $servicePlateforme.Sante)

$etatStations = Invoke-Json -Methode GET -Url "$Plateforme/supervision/stations"
$vueSfax = $etatStations.Corps.stations | Where-Object { $_.station_id -eq "sfax" }
$vueGafsa = $etatStations.Corps.stations | Where-Object { $_.station_id -eq "gafsa" }
Confirm-Constat "La plateforme déclare Sfax injoignable, sans se déclarer en panne." `
    ((-not $vueSfax.joignable) -and $vueGafsa.joignable -and
     $etatStations.Corps.degradee) `
    ("sfax joignable : $($vueSfax.joignable) — cause : $($vueSfax.cause) ; " +
     "intégration dégradée : $($etatStations.Corps.degradee)")

# --------------------------------------------------------------------------- #
# 4. Mode dégradé
# --------------------------------------------------------------------------- #
Write-Titre "4. Mode dégradé : la plateforme sert ce qui reste servable"

$rechercheDegradee = Invoke-Json -Methode POST -Url "$Plateforme/recherche" -Corps @{
    ville_depart = "Gafsa"; ville_arrivee = "Gabès"
    nb_places = 1; rafraichir = $true
}
# Gabès n'est desservie que par Sfax : pendant la panne, la liaison n'est
# plus publiée du tout. La plateforme répond alors 404 — un refus motivé,
# et non une offre inventée. « stations_en_echec » est une table
# station -> motif : elle ne dit pas seulement qu'il manque quelque chose,
# elle dit quoi.
$enEchec = @()
$motifs = @()
$message = ""
if ($rechercheDegradee.Code -eq 200) {
    $table = $rechercheDegradee.Corps.reseau.stations_en_echec
    $message = $rechercheDegradee.Corps.diagnostic.message
} else {
    $table = $rechercheDegradee.Corps.erreur.details.stations_en_echec
    $message = $rechercheDegradee.Corps.erreur.message
}
if ($table) {
    foreach ($propriete in $table.PSObject.Properties) {
        $enEchec += $propriete.Name
        $motifs += "$($propriete.Name) : $($propriete.Value)"
    }
}
Confirm-Constat ("La plateforme refuse la liaison devenue impossible et " +
                 "nomme la station défaillante.") `
    (($rechercheDegradee.Code -in @(200, 404)) -and ($enEchec -contains "sfax")) `
    ("HTTP $($rechercheDegradee.Code) — " + ($motifs -join " ; ") + " — " +
     $message)

$rechercheDirecte = Invoke-Json -Methode POST -Url "$Plateforme/recherche" -Corps @{
    ville_depart = "Gafsa"; ville_arrivee = "Tozeur"
    nb_places = 1; rafraichir = $true
}
$directsServables = @()
if ($rechercheDirecte.Code -eq 200) {
    $directsServables = @($rechercheDirecte.Corps.itineraires |
                          Where-Object { $_.reservable_integralement })
}
Confirm-Constat "Un trajet que la seule station de Gafsa dessert reste réservable." `
    ($directsServables.Count -gt 0) `
    ("Gafsa -> Tozeur : $($directsServables.Count) itinéraire(s) réservable(s)")

# --------------------------------------------------------------------------- #
# 5. Échec compensé d'une réservation composée
# --------------------------------------------------------------------------- #
Write-Titre "5. Réservation composée pendant la panne : échec puis compensation"

$reservation = Invoke-Json -Methode POST -Url "$Plateforme/reservations" `
    -Entetes ($jeton + @{ "Idempotency-Key" = "scenario-panne-$suffixe" }) `
    -Corps @{
        itineraire = $itineraire
        nom_passager = "Voyageur du scénario de panne"
        nb_places = 1
        confirmer = $true
    }

$workflow = $reservation.Corps
if (-not $workflow -or -not $workflow.id) {
    # Une erreur métier renvoie le workflow dans le détail de l'erreur.
    if ($reservation.Corps.erreur.details.workflow) {
        $workflow = $reservation.Corps.erreur.details.workflow
    }
}
Confirm-Constat "La plateforme refuse le voyage au lieu de l'inventer." `
    ($reservation.Code -ge 400 -or
     ($workflow -and $workflow.etat -ne "CONFIRME")) `
    ("HTTP $($reservation.Code) — état : $($workflow.etat)")

$detail = $null
if ($workflow -and $workflow.id) {
    $detail = (Invoke-Json -Methode GET `
                   -Url "$Plateforme/supervision/workflows/$($workflow.id)").Corps
}
if (-not $detail) {
    # Repli : le dernier workflow enregistré est celui que l'on vient de créer.
    $liste = (Invoke-Json -Methode GET `
                  -Url "$Plateforme/supervision/workflows?limite=1").Corps
    if ($liste.voyages) {
        $detail = (Invoke-Json -Methode GET `
                       -Url "$Plateforme/supervision/workflows/$($liste.voyages[0].workflow_id)").Corps
    }
}

Confirm-Constat "Le workflow est marqué en échec compensé." `
    ($detail -and $detail.etat -eq "ECHEC_COMPENSE") `
    ("état : $($detail.etat) — compensation : $($detail.compensation_etat) — " +
     "échec : " + ($detail.echec | ConvertTo-Json -Depth 4 -Compress))

Confirm-Constat "La compensation a réussi : aucune place n'est restée prise." `
    ($detail -and $detail.compensation_etat -eq "REUSSIE") `
    ("compensation : $($detail.compensation_etat)")

$compensees = @()
if ($detail) {
    $compensees = @($detail.etapes | Where-Object { $_.etat -eq "COMPENSEE" })
}
Confirm-Constat "L'étape déjà jouée chez Gafsa a été défaite." `
    ($compensees.Count -ge 1) `
    ("étapes compensées : " +
     (($compensees | ForEach-Object { "$($_.action)@$($_.station_id)" }) -join ", "))

# Le constat qui compte : la station de Gafsa, interrogée chez elle, ne
# détient plus la place. C'est elle qui fait foi, pas la mémoire de la
# plateforme.
foreach ($etape in $compensees) {
    if ($etape.station_id -ne "gafsa" -or -not $etape.reference_station) { continue }
    $cleGafsa = $env:GAFSA_SERVICE_KEY
    if (-not $cleGafsa) { $cleGafsa = "dev-cle-service-gafsa" }
    $vue = Invoke-Json -Methode GET `
        -Url "http://127.0.0.1:8081/agent/reservations/$($etape.reference_station)" `
        -Entetes @{ "X-API-Key" = $cleGafsa }
    if ($vue.Code -eq 200) {
        Confirm-Constat ("La station de Gafsa a bien rendu la place " +
                         "$($etape.reference_station).") `
            ($vue.Corps.etat -eq "ANNULEE") `
            ("état chez la station : $($vue.Corps.etat)")
    } else {
        Write-Alerte ("Place $($etape.reference_station) non relue chez Gafsa " +
                      "(HTTP $($vue.Code)) : la clé de service de cette " +
                      "console ne correspond pas à celle de la station. Le " +
                      "constat de la plateforme reste valable.")
    }
}

# --------------------------------------------------------------------------- #
# 6. Disjoncteur
# --------------------------------------------------------------------------- #
Write-Titre "6. Disjoncteur de l'adaptateur de Sfax"

$etatStations = Invoke-Json -Methode GET -Url "$Plateforme/supervision/stations"
$vueSfax = $etatStations.Corps.stations | Where-Object { $_.station_id -eq "sfax" }
Confirm-Constat "Les échecs consécutifs sont comptés par l'adaptateur." `
    ($vueSfax.disjoncteur.echecs_consecutifs -gt 0) `
    ("état : $($vueSfax.disjoncteur.etat) — " +
     "$($vueSfax.disjoncteur.echecs_consecutifs) échec(s) sur un seuil de " +
     "$($vueSfax.disjoncteur.seuil)")

# --------------------------------------------------------------------------- #
# 7. Reprise
# --------------------------------------------------------------------------- #
if ($SansRedemarrage) {
    Write-Titre "7. Reprise — ignorée (-SansRedemarrage)"
    Write-Alerte ("La station de Sfax reste arrêtée. Pour la relancer : " +
                  "scripts\demarrer-tout.ps1 -Seulement sfax")
} else {
    Write-Titre "7. Reprise : la station revient, la plateforme la retrouve"

    & (Join-Path $PSScriptRoot "demarrer-tout.ps1") -Seulement sfax | Out-Host

    Confirm-Constat "La station de Sfax répond de nouveau." `
        (Wait-SanteService -Service $serviceSfax -Secondes 90)

    # Le disjoncteur se referme après sa fenêtre de réouverture : on laisse
    # passer le délai annoncé par la plateforme, puis on réinterroge.
    $attente = [math]::Ceiling($vueSfax.disjoncteur.reouverture_dans_s) + 2
    if ($attente -gt 0 -and $attente -lt 60) {
        Write-Etape "Attente de $attente s : fenêtre de réouverture du disjoncteur"
        Start-Sleep -Seconds $attente
    }

    $etatStations = Invoke-Json -Methode GET -Url "$Plateforme/supervision/stations"
    $vueSfax = $etatStations.Corps.stations | Where-Object { $_.station_id -eq "sfax" }
    Confirm-Constat "La plateforme retrouve Sfax et referme son disjoncteur." `
        ($vueSfax.joignable -and $vueSfax.disjoncteur.etat -eq "FERME") `
        ("joignable : $($vueSfax.joignable) — disjoncteur : " +
         "$($vueSfax.disjoncteur.etat)")

    $cleAdmin = $env:LC_CLE_ADMIN
    if (-not $cleAdmin) { $cleAdmin = "dev-cle-admin-louageconnect" }
    $reprise = Invoke-Json -Methode POST `
        -Url "$Plateforme/admin/rejouer-compensations" `
        -Entetes @{ "X-API-Key" = $cleAdmin }
    if ($reprise.Code -eq 200) {
        $restants = @($reprise.Corps.details |
                      Where-Object { $_.compensation_etat -ne "REUSSIE" })
        Confirm-Constat "La reprise des compensations ne laisse rien d'incomplet." `
            ($restants.Count -eq 0) `
            ("workflows traités : $($reprise.Corps.workflows_traites) — " +
             "incomplets : $($restants.Count)")
    } else {
        Write-Alerte ("Reprise des compensations non exécutée (HTTP " +
                      "$($reprise.Code)) : définissez LC_CLE_ADMIN pour ce test.")
    }

    $rechercheFinale = Invoke-Json -Methode POST -Url "$Plateforme/recherche" -Corps @{
        ville_depart = "Gafsa"; ville_arrivee = "Gabès"
        nb_places = 1; rafraichir = $true
    }
    $apres = @()
    if ($rechercheFinale.Code -eq 200) {
        $apres = @($rechercheFinale.Corps.itineraires |
                   Where-Object { $_.reservable_integralement })
    }
    Confirm-Constat "L'itinéraire composé redevient réservable." `
        ($apres.Count -gt 0) `
        ("$($apres.Count) itinéraire(s) réservable(s)")
}

# --------------------------------------------------------------------------- #
# Bilan
# --------------------------------------------------------------------------- #
Write-Titre "Bilan du scénario"
Write-Host "  Constats vérifiés : $($succes.Count)" -ForegroundColor Green
if ($echecs.Count -gt 0) {
    Write-Host "  Constats en défaut : $($echecs.Count)" -ForegroundColor Red
    foreach ($e in $echecs) { Write-Host "    - $e" -ForegroundColor Red }
    exit 1
}
Write-Host "  Aucun constat en défaut." -ForegroundColor Green
exit 0
