// Tableau de bord technique : voir fonctionner l'intégration.
//
// Tout ce qui s'affiche ici est mesuré, pas raconté : les appels de services
// Web réellement émis par la plateforme, leurs durées, leurs enveloppes SOAP
// et corps JSON, les workflows Saga avec leurs compensations, et les
// événements livrés par les stations.

import { useCallback, useState } from 'react'
import { plateforme, adresseTempsReel, ADRESSE_PLATEFORME, STATIONS } from '../api/services.js'
import { useRessource, useTempsReel } from '../hooks.js'
import {
  Bouton,
  Brut,
  Cadre,
  Champ,
  Erreur,
  Etiquette,
  EtatChargement,
  Indicateur,
  Info,
  Tableau,
  heure,
  horodatage,
} from '../composants.jsx'

/* ----------------------------------------------------------- flux en direct */
function FluxAppels() {
  const canal = useTempsReel(adresseTempsReel('technique'), { memoire: 300 })
  const appels = canal.messages.filter((m) => m.type === 'APPEL_SERVICE_WEB')
  const evenements = canal.messages.filter((m) => m.type === 'EVENEMENT_STATION')

  return (
    <Cadre
      titre="Appels de services Web en direct"
      sous_titre="Chaque ligne est un appel sortant réellement émis par la plateforme vers une station, diffusé par WebSocket au moment où il se termine."
      outils={
        <>
          <span className={`pastille pastille--${canal.etat.toLowerCase()}`}>
            canal {canal.etat.toLowerCase()}
            {canal.nbReconnexions > 0 ? ` · ${canal.nbReconnexions} reconnexion(s)` : ''}
          </span>
          <Bouton variante="petit" onClick={canal.vider}>
            Vider l’affichage
          </Bouton>
        </>
      }
    >
      {appels.length === 0 && (
        <Info>
          Aucun appel observé depuis l’ouverture de cette page. Lancez une recherche ou une
          réservation dans l’espace voyageur : les appels apparaîtront ici en temps réel.
        </Info>
      )}
      <div className="flux">
        {appels.map((message, index) => {
          const a = message.donnees
          return (
            <div key={`${a.horodatage}-${index}`} className="flux__ligne">
              <span className="flux__heure">{heure(message.horodatage)}</span>
              <Etiquette>{a.protocole}</Etiquette>
              <span className="flux__texte">
                <b>{a.station_id}</b> · {a.operation}
                {a.cause ? ` · ${a.cause}` : ''}
                {a.correlation_id ? (
                  <span className="mono" style={{ marginLeft: '0.4rem', opacity: 0.7 }}>
                    {a.correlation_id}
                  </span>
                ) : null}
              </span>
              <span className="flux__duree">
                {a.succes ? '' : '⨯ '}
                {a.duree_ms} ms
              </span>
            </div>
          )
        })}
      </div>
      {evenements.length > 0 && (
        <>
          <hr className="separateur" />
          <h3>Événements livrés par les stations pendant cette session</h3>
          <div className="flux" style={{ maxHeight: '160px' }}>
            {evenements.map((message, index) => {
              const e = message.donnees
              return (
                <div key={`${e.event_id}-${index}`} className="flux__ligne">
                  <span className="flux__heure">{heure(message.horodatage)}</span>
                  <Etiquette ton={e.doublon ? 'attention' : 'ok'}>
                    {e.doublon ? 'doublon' : 'nouveau'}
                  </Etiquette>
                  <span className="flux__texte">
                    <b>{e.station_id}</b> · {e.type_evenement}{' '}
                    <span className="mono" style={{ opacity: 0.7 }}>
                      {e.event_id}
                    </span>
                  </span>
                  <span className="flux__duree">{e.protocole}</span>
                </div>
              )
            })}
          </div>
        </>
      )}
    </Cadre>
  )
}

/* -------------------------------------------------------------------- santé */
function Sante() {
  const plateformeSante = useRessource(() => plateforme.get('/sante'), [], { intervalle: 15000 })
  const stations = useRessource(() => plateforme.get('/supervision/stations'), [], {
    intervalle: 15000,
  })
  const integration = useRessource(() => plateforme.get('/supervision/integration'), [])

  return (
    <>
      <Cadre
        titre="Santé de l’intégration"
        sous_titre="La santé de la plateforme et celle des stations sont mesurées séparément : la plateforme reste debout quand une station tombe, et l'affichage le dit."
        outils={
          <Bouton
            variante="petit"
            onClick={() => {
              plateformeSante.recharger().catch(() => {})
              stations.recharger().catch(() => {})
            }}
          >
            Actualiser
          </Bouton>
        }
      >
        <Erreur erreur={plateformeSante.erreur} />
        {plateformeSante.donnees && (
          <div className="indicateurs">
            <Indicateur titre="Plateforme" valeur={plateformeSante.donnees.statut} />
            <Indicateur titre="Version du contrat" valeur={plateformeSante.donnees.version_contrat} />
            <Indicateur
              titre="Horloge"
              valeur={plateformeSante.donnees.horloge?.mode}
              precision={`vitesse ×${plateformeSante.donnees.horloge?.vitesse}`}
            />
            <Indicateur
              titre="Workflows exécutés"
              valeur={plateformeSante.donnees.workflows?.workflows}
            />
            <Indicateur
              titre="Annuaire dynamique"
              valeur={plateformeSante.donnees.catalogue?.annuaire_dynamique ? 'oui' : 'non'}
              precision="Catalogue statique de partenaires, par choix d’architecture."
            />
          </div>
        )}

        <hr className="separateur" />
        <EtatChargement ressource={stations} libelle="Santé des stations" />
        <Tableau
          colonnes={[
            { cle: 'station_id', titre: 'Station' },
            { cle: 'protocole', titre: 'Protocole', rendu: (s) => <Etiquette>{s.protocole}</Etiquette> },
            {
              cle: 'statut',
              titre: 'Statut',
              rendu: (s) => <Etiquette ton={s.statut === 'OK' ? 'ok' : 'risque'}>{s.statut}</Etiquette>,
            },
            {
              cle: 'duree_appel_ms',
              titre: 'Appel santé',
              classe: 'num',
              rendu: (s) => (s.duree_appel_ms === null ? '—' : `${s.duree_appel_ms} ms`),
            },
            { cle: 'louages_actifs', titre: 'Louages actifs', classe: 'num' },
            {
              cle: 'version_contrat',
              titre: 'Contrat',
              rendu: (s) => s.version_contrat || '—',
            },
            {
              cle: 'disjoncteur',
              titre: 'Disjoncteur',
              rendu: (s) => (
                <Etiquette ton={s.disjoncteur?.ouvert ? 'risque' : 'ok'}>
                  {s.disjoncteur?.ouvert
                    ? `ouvert ${Math.round(s.disjoncteur.secondes_restantes)} s`
                    : `fermé (${s.disjoncteur?.echecs_consecutifs ?? 0} échec(s))`}
                </Etiquette>
              ),
            },
            {
              cle: 'erreur',
              titre: 'Dernière erreur',
              rendu: (s) => s.erreur || s.message || '—',
            },
          ]}
          lignes={stations.donnees?.stations || []}
          cleLigne={(s) => s.station_id}
          vide="Aucune station déclarée."
        />
        {stations.donnees?.degradee && (
          <Info ton="attention">
            Vue dégradée : au moins une station n’a pas répondu. Les écrans voyageur affichent
            alors une offre partielle plutôt qu’une offre inventée.
          </Info>
        )}
      </Cadre>

      <Cadre
        titre="Catalogue de partenaires et adaptateurs"
        sous_titre="Le catalogue est un fichier de configuration statique. Aucun annuaire dynamique, aucune découverte automatique : les partenaires sont déclarés, pas devinés."
      >
        <EtatChargement ressource={integration} libelle="Catalogue" />
        <Tableau
          colonnes={[
            { cle: 'id', titre: 'Station' },
            { cle: 'protocole', titre: 'Protocole', rendu: (s) => <Etiquette>{s.protocole}</Etiquette> },
            { cle: 'adaptateur', titre: 'Adaptateur retenu', classe: 'mono-cell' },
            { cle: 'adresse_service', titre: 'Point d’accès', classe: 'mono-cell' },
            { cle: 'adresse_contrat', titre: 'Contrat', classe: 'mono-cell' },
            {
              cle: 'secret',
              titre: 'Secret fourni par variable d’environnement',
              rendu: (s) => (
                <Etiquette ton={s.authentification?.secret_fourni ? 'ok' : 'attention'}>
                  {s.authentification?.variable_env}
                  {s.authentification?.secret_fourni ? ' — défini' : ' — valeur de développement'}
                </Etiquette>
              ),
            },
            {
              cle: 'politique',
              titre: 'Délais et tentatives',
              rendu: (s) =>
                `${s.politique?.delai_total_s} s · ${s.politique?.tentatives_max} tentative(s) · disjoncteur à ${s.politique?.seuil_disjoncteur}`,
            },
          ]}
          lignes={integration.donnees?.stations || []}
          cleLigne={(s) => s.id}
        />
        {integration.donnees && (
          <p className="fraicheur">
            Catalogue version {integration.donnees.version_catalogue} —{' '}
            <span className="mono">{integration.donnees.fichier_catalogue}</span>
          </p>
        )}
      </Cadre>
    </>
  )
}

/* ---------------------------------------------------------------- contrats */
function Contrats() {
  const contrats = useRessource(() => plateforme.get('/supervision/contrats'), [])
  return (
    <Cadre
      titre="Contrats de service réellement publiés"
      sous_titre="Chaque document est téléchargé depuis l'adresse annoncée au moment de l'affichage : il ne s'agit pas d'une copie locale."
      outils={
        <Bouton variante="petit" onClick={() => contrats.recharger().catch(() => {})}>
          Revérifier
        </Bouton>
      }
    >
      <EtatChargement ressource={contrats} libelle="Contrats" />
      {(contrats.donnees?.contrats || []).map((contrat) => (
        <div key={contrat.station_id} className="itineraire">
          <div className="itineraire__entete">
            <span className="itineraire__trajet">{contrat.station_id}</span>
            <span className="rangee">
              <Etiquette>{contrat.protocole}</Etiquette>
              <Etiquette ton={contrat.publie ? 'ok' : 'risque'}>
                {contrat.publie ? 'publié' : 'indisponible'}
              </Etiquette>
            </span>
          </div>
          <div className="itineraire__chiffres">
            <span>
              Version attendue <b>{contrat.version_contrat_attendue}</b>
            </span>
            {contrat.publie && (
              <>
                <span>
                  Type <b>{contrat.type_contenu}</b>
                </span>
                <span>
                  Taille <b>{contrat.taille_octets} octets</b>
                </span>
              </>
            )}
          </div>
          <div className="rangee">
            <a href={contrat.adresse_contrat} target="_blank" rel="noreferrer">
              {contrat.protocole === 'SOAP' ? 'WSDL' : 'OpenAPI'}
            </a>
            {contrat.adresse_schema && (
              <a href={contrat.adresse_schema} target="_blank" rel="noreferrer">
                schéma XSD
              </a>
            )}
            {contrat.adresse_documentation && (
              <a href={contrat.adresse_documentation} target="_blank" rel="noreferrer">
                documentation
              </a>
            )}
            <span className="mono">{contrat.adresse_service}</span>
          </div>
          {contrat.erreur && <Erreur>{contrat.erreur}</Erreur>}
          {contrat.extrait && <Brut titre="Début du document téléchargé" valeur={contrat.extrait} />}
        </div>
      ))}
      <Info>
        La plateforme publie elle aussi son contrat :{' '}
        <a href={`${ADRESSE_PLATEFORME}/openapi.json`} target="_blank" rel="noreferrer">
          OpenAPI
        </a>{' '}
        et{' '}
        <a href={`${ADRESSE_PLATEFORME}/docs`} target="_blank" rel="noreferrer">
          documentation interactive
        </a>
        . Elle est donc fournisseur autant que consommatrice.
      </Info>
    </Cadre>
  )
}

/* ----------------------------------------------------------------- journal */
function Journal() {
  const [station, setStation] = useState('')
  const [succes, setSucces] = useState('')
  const [avecCorps, setAvecCorps] = useState(false)
  const appels = useRessource(
    () =>
      plateforme.get('/supervision/appels', {
        parametres: {
          limite: 120,
          station_id: station || undefined,
          succes: succes === '' ? undefined : succes,
          avec_corps: avecCorps,
        },
      }),
    [station, succes, avecCorps],
  )
  const statistiques = useRessource(() => plateforme.get('/supervision/appels/statistiques'), [], {
    intervalle: 10000,
  })

  const stats = statistiques.donnees

  return (
    <>
      <Cadre
        titre="Indicateurs des appels de services Web"
        sous_titre="Mesures prises sur les appels réellement effectués depuis le démarrage de la plateforme."
      >
        <EtatChargement ressource={statistiques} libelle="Indicateurs" />
        {stats && stats.appels > 0 ? (
          <>
            <div className="indicateurs">
              <Indicateur titre="Appels émis" valeur={stats.appels} />
              <Indicateur titre="Succès" valeur={stats.succes} />
              <Indicateur titre="Échecs" valeur={stats.echecs} />
              <Indicateur titre="Durée moyenne" valeur={stats.duree_moyenne_ms} unite="ms" />
              <Indicateur titre="Durée p95" valeur={stats.duree_p95_ms} unite="ms" />
            </div>
            <hr className="separateur" />
            <Tableau
              colonnes={[
                { cle: 'station_id', titre: 'Station' },
                {
                  cle: 'protocole',
                  titre: 'Protocole',
                  rendu: (e) => <Etiquette>{e.protocole}</Etiquette>,
                },
                { cle: 'appels', titre: 'Appels', classe: 'num' },
                {
                  cle: 'taux_succes',
                  titre: 'Taux de succès',
                  classe: 'num',
                  rendu: (e) => `${Math.round(e.taux_succes * 1000) / 10} %`,
                },
                { cle: 'duree_moyenne_ms', titre: 'Moyenne', classe: 'num', rendu: (e) => `${e.duree_moyenne_ms} ms` },
                { cle: 'duree_p95_ms', titre: 'p95', classe: 'num', rendu: (e) => `${e.duree_p95_ms} ms` },
                { cle: 'duree_max_ms', titre: 'Maximum', classe: 'num', rendu: (e) => `${e.duree_max_ms} ms` },
                {
                  cle: 'causes',
                  titre: 'Causes d’échec',
                  rendu: (e) =>
                    Object.keys(e.causes || {}).length === 0
                      ? '—'
                      : Object.entries(e.causes)
                          .map(([cause, n]) => `${cause} ×${n}`)
                          .join(', '),
                },
              ]}
              lignes={stats.par_station || []}
              cleLigne={(e) => `${e.station_id}/${e.protocole}`}
            />
            <p className="fraicheur">
              Fenêtre d’observation : {stats.fenetre?.taille_max} appels au maximum, du{' '}
              {horodatage(stats.fenetre?.depuis)} au {horodatage(stats.fenetre?.jusqua)}.
            </p>
          </>
        ) : (
          <Info>{stats?.message || 'Aucun appel mesuré.'}</Info>
        )}
      </Cadre>

      <Cadre
        titre="Journal des appels"
        sous_titre="Les clés et jetons sont masqués à l'enregistrement : le journal est consultable sans exposer de secret."
        outils={
          <>
            <select value={station} onChange={(e) => setStation(e.target.value)}>
              <option value="">toutes les stations</option>
              {Object.values(STATIONS).map((s) => (
                <option key={s.id} value={s.id}>
                  {s.id}
                </option>
              ))}
            </select>
            <select value={succes} onChange={(e) => setSucces(e.target.value)}>
              <option value="">succès et échecs</option>
              <option value="true">succès seulement</option>
              <option value="false">échecs seulement</option>
            </select>
            <label className="pastille" style={{ gap: '0.35rem' }}>
              <input
                type="checkbox"
                checked={avecCorps}
                onChange={(e) => setAvecCorps(e.target.checked)}
              />
              enveloppes et corps
            </label>
            <Bouton variante="petit" onClick={() => appels.recharger().catch(() => {})}>
              Actualiser
            </Bouton>
          </>
        }
      >
        <EtatChargement ressource={appels} libelle="Journal" />
        <Tableau
          colonnes={[
            { cle: 'horodatage', titre: 'Heure', rendu: (a) => heure(a.horodatage) },
            { cle: 'protocole', titre: 'Proto.', rendu: (a) => <Etiquette>{a.protocole}</Etiquette> },
            { cle: 'station_id', titre: 'Station' },
            { cle: 'operation', titre: 'Opération' },
            { cle: 'adresse', titre: 'Adresse', classe: 'mono-cell' },
            {
              cle: 'statut_http',
              titre: 'HTTP',
              classe: 'num',
              rendu: (a) => a.statut_http ?? '—',
            },
            { cle: 'duree_ms', titre: 'Durée', classe: 'num', rendu: (a) => `${a.duree_ms} ms` },
            {
              cle: 'succes',
              titre: 'Résultat',
              rendu: (a) => (
                <Etiquette ton={a.succes ? 'ok' : 'risque'}>
                  {a.succes ? 'succès' : a.cause || 'échec'}
                </Etiquette>
              ),
            },
            {
              cle: 'tentative',
              titre: 'Tent.',
              classe: 'num',
              rendu: (a) => a.tentative ?? '—',
            },
            {
              cle: 'correlation_id',
              titre: 'Corrélation',
              classe: 'mono-cell',
              rendu: (a) => a.correlation_id || '—',
            },
            {
              cle: 'corps',
              titre: 'Échange',
              rendu: (a) =>
                a.requete_brute || a.reponse_brute ? (
                  <Brut
                    titre="requête / réponse"
                    valeur={`--- requête ---\n${a.requete_brute || '(non journalisée)'}\n\n--- réponse ---\n${
                      a.reponse_brute || '(non journalisée)'
                    }`}
                  />
                ) : (
                  '—'
                ),
            },
          ]}
          lignes={appels.donnees?.appels || []}
          cleLigne={(a, i) => `${a.horodatage}-${i}`}
          vide="Aucun appel dans le journal."
        />
      </Cadre>
    </>
  )
}

/* -------------------------------------------------------------- corrélation */
function Trace() {
  const [identifiant, setIdentifiant] = useState('')
  const [trace, setTrace] = useState(null)
  const [erreur, setErreur] = useState(null)
  const [enCours, setEnCours] = useState(false)

  const chercher = async (evenement) => {
    evenement?.preventDefault()
    setErreur(null)
    setEnCours(true)
    try {
      setTrace(
        await plateforme.get(`/supervision/correlations/${encodeURIComponent(identifiant.trim())}`, {
          parametres: { avec_corps: true },
        }),
      )
    } catch (exception) {
      setErreur(exception)
      setTrace(null)
    } finally {
      setEnCours(false)
    }
  }

  return (
    <Cadre
      titre="Trace d’une corrélation"
      sous_titre="Un identifiant unique traverse le navigateur, la plateforme et les deux stations. Collez-le ici pour revoir la suite exacte des appels SOAP et REST qu'une opération a provoqués."
    >
      <form onSubmit={chercher}>
        <div className="ligne-champs">
          <Champ libelle="Identifiant de corrélation">
            <input
              value={identifiant}
              onChange={(e) => setIdentifiant(e.target.value)}
              placeholder="recherche-… / wf-…"
              size={34}
            />
          </Champ>
          <button type="submit" className="bouton" disabled={enCours || identifiant.trim() === ''}>
            {enCours ? 'Recherche…' : 'Afficher la trace'}
          </button>
        </div>
      </form>
      <Erreur erreur={erreur} />
      {trace && (
        <>
          <div className="indicateurs">
            <Indicateur titre="Appels" valeur={trace.nb_appels} />
            <Indicateur titre="Échecs" valeur={trace.echecs} />
            <Indicateur titre="Durée cumulée" valeur={trace.duree_cumulee_ms} unite="ms" />
            <Indicateur titre="Protocoles" valeur={(trace.protocoles || []).join(' + ') || '—'} />
            <Indicateur titre="Stations" valeur={(trace.stations || []).join(' + ') || '—'} />
          </div>
          <hr className="separateur" />
          <Tableau
            colonnes={[
              { cle: 'ordre', titre: '#', classe: 'num', rendu: (_, i) => i + 1 },
              { cle: 'horodatage', titre: 'Heure', rendu: (a) => heure(a.horodatage) },
              { cle: 'protocole', titre: 'Proto.', rendu: (a) => <Etiquette>{a.protocole}</Etiquette> },
              { cle: 'station_id', titre: 'Station' },
              { cle: 'operation', titre: 'Opération' },
              { cle: 'duree_ms', titre: 'Durée', classe: 'num', rendu: (a) => `${a.duree_ms} ms` },
              {
                cle: 'succes',
                titre: 'Résultat',
                rendu: (a) => (
                  <Etiquette ton={a.succes ? 'ok' : 'risque'}>
                    {a.succes ? 'succès' : a.cause}
                  </Etiquette>
                ),
              },
              {
                cle: 'echange',
                titre: 'Échange',
                rendu: (a) => (
                  <Brut
                    titre={a.protocole === 'SOAP' ? 'enveloppes SOAP' : 'corps JSON'}
                    valeur={`--- requête ---\n${a.requete_brute || '(non journalisée)'}\n\n--- réponse ---\n${
                      a.reponse_brute || '(non journalisée)'
                    }`}
                  />
                ),
              },
            ]}
            lignes={trace.appels || []}
            cleLigne={(a, i) => `${a.horodatage}-${i}`}
            vide="Aucun appel pour cette corrélation."
          />
        </>
      )}
    </Cadre>
  )
}

/* ------------------------------------------------------------------ sagas */
function Workflows() {
  const [detail, setDetail] = useState(null)
  const workflows = useRessource(
    () => plateforme.get('/supervision/workflows', { parametres: { limite: 25 } }),
    [],
    { intervalle: 12000 },
  )
  const saga = useRessource(() => plateforme.get('/supervision/saga'), [], { intervalle: 12000 })

  const ouvrir = async (id) => {
    try {
      setDetail(await plateforme.get(`/supervision/workflows/${id}`))
    } catch {
      setDetail(null)
    }
  }

  return (
    <>
      <Cadre
        titre="Orchestration Saga"
        sous_titre="Il n'existe pas de transaction distribuée entre services autonomes : un échec est rattrapé par des transactions compensatoires, exécutées en ordre inverse."
        outils={
          <Bouton
            variante="petit"
            onClick={() => {
              workflows.recharger().catch(() => {})
              saga.recharger().catch(() => {})
            }}
          >
            Actualiser
          </Bouton>
        }
      >
        <EtatChargement ressource={saga} libelle="Indicateurs Saga" />
        {saga.donnees && (
          <>
            <div className="indicateurs">
              <Indicateur titre="Workflows exécutés" valeur={saga.donnees.workflows} />
              <Indicateur
                titre="Étapes enregistrées"
                valeur={(saga.donnees.etapes || []).reduce((t, e) => t + e.nombre, 0)}
                precision="Blocages et confirmations, compensations comprises."
              />
              <Indicateur
                titre="Étapes compensées"
                valeur={(saga.donnees.etapes || [])
                  .filter((e) => e.etat === 'COMPENSEE')
                  .reduce((t, e) => t + e.nombre, 0)}
                precision="Effets défaits après un échec ou une annulation."
              />
            </div>
            <div className="rangee" style={{ marginTop: '0.6rem' }}>
              <span className="paire__cle">États :</span>
              {Object.entries(saga.donnees.par_etat || {}).map(([etat, nombre]) => (
                <Etiquette key={etat}>{`${etat} : ${nombre}`}</Etiquette>
              ))}
            </div>
            {Object.keys(saga.donnees.compensations || {}).length > 0 && (
              <div className="rangee" style={{ marginTop: '0.4rem' }}>
                <span className="paire__cle">Compensations :</span>
                {Object.entries(saga.donnees.compensations).map(([etat, nombre]) => (
                  <Etiquette key={etat}>{`${etat} : ${nombre}`}</Etiquette>
                ))}
              </div>
            )}
            {(saga.donnees.etapes || []).length > 0 && (
              <>
                <hr className="separateur" />
                <h3>Étapes par action et par état</h3>
                <Tableau
                  colonnes={[
                    { cle: 'action', titre: 'Action' },
                    { cle: 'etat', titre: 'État', rendu: (e) => <Etiquette>{e.etat}</Etiquette> },
                    { cle: 'nombre', titre: 'Nombre', classe: 'num' },
                  ]}
                  lignes={saga.donnees.etapes}
                  cleLigne={(e) => `${e.action}-${e.etat}`}
                />
              </>
            )}
          </>
        )}

        <hr className="separateur" />
        <Tableau
          colonnes={[
            { cle: 'workflow_id', titre: 'Workflow', classe: 'mono-cell' },
            {
              cle: 'trajet',
              titre: 'Trajet',
              rendu: (w) => `${w.ville_depart} → ${w.ville_arrivee}`,
            },
            { cle: 'type', titre: 'Type' },
            { cle: 'etat', titre: 'État', rendu: (w) => <Etiquette>{w.etat}</Etiquette> },
            { cle: 'nb_segments', titre: 'Segments', classe: 'num' },
            { cle: 'stations', titre: 'Stations', rendu: (w) => w.stations.join(', ') || '—' },
            {
              cle: 'compensation_etat',
              titre: 'Compensation',
              rendu: (w) =>
                w.compensation_etat ? <Etiquette>{w.compensation_etat}</Etiquette> : '—',
            },
            {
              cle: 'echec',
              titre: 'Échec',
              rendu: (w) => (w.echec ? `${w.echec.code}` : '—'),
            },
            { cle: 'cree_le', titre: 'Créé le', rendu: (w) => horodatage(w.cree_le) },
            {
              cle: 'actions',
              titre: '',
              rendu: (w) => (
                <Bouton variante="petit" onClick={() => ouvrir(w.workflow_id)}>
                  Étapes
                </Bouton>
              ),
            },
          ]}
          lignes={workflows.donnees?.voyages || []}
          cleLigne={(w) => w.workflow_id}
          vide="Aucun workflow exécuté pour le moment."
        />
      </Cadre>

      {detail && (
        <Cadre
          titre={`Workflow ${detail.id}`}
          sous_titre={`Corrélation ${detail.correlation_id} — ${
            detail.etapes?.length || 0
          } étape(s). Les clés d'idempotence sont stables : rejouer une étape ne duplique rien.`}
          outils={
            <Bouton variante="petit" onClick={() => setDetail(null)}>
              Fermer
            </Bouton>
          }
        >
          <div className="rangee" style={{ marginBottom: '0.6rem' }}>
            <Etiquette>{detail.etat}</Etiquette>
            {detail.compensation_etat && (
              <Etiquette ton="attention">compensation {detail.compensation_etat}</Etiquette>
            )}
            <span className="pastille">échéance {horodatage(detail.echeance_le)}</span>
          </div>
          {detail.echec && (
            <Erreur>
              <strong>{detail.echec.code} — </strong>
              {detail.echec.message}
            </Erreur>
          )}
          <Tableau
            colonnes={[
              { cle: 'rang', titre: 'Rang', classe: 'num' },
              { cle: 'action', titre: 'Action' },
              { cle: 'station_id', titre: 'Station' },
              {
                cle: 'operation',
                titre: 'Opération',
                rendu: (e) => (
                  <>
                    <Etiquette ton="neutre">{e.protocole}</Etiquette> {e.operation}
                  </>
                ),
              },
              {
                // Le rang d'un segment est porté par la requête envoyée à la
                // station : c'est elle qui fait foi.
                cle: 'segment',
                titre: 'Segment',
                classe: 'num',
                rendu: (e) => e.requete?.segment ?? '—',
              },
              { cle: 'etat', titre: 'État', rendu: (e) => <Etiquette>{e.etat}</Etiquette> },
              { cle: 'compensation', titre: 'Compensation' },
              {
                cle: 'reference_station',
                titre: 'Référence station',
                classe: 'mono-cell',
                rendu: (e) => e.reference_station || '—',
              },
              {
                cle: 'cle_idempotence',
                titre: 'Clé d’idempotence',
                classe: 'mono-cell',
              },
              { cle: 'tentatives', titre: 'Tent.', classe: 'num' },
              {
                cle: 'erreur',
                titre: 'Erreur',
                rendu: (e) => e.erreur_message || '—',
              },
              {
                cle: 'maj_le',
                titre: 'Dernière mise à jour',
                rendu: (e) => (e.maj_le ? horodatage(e.maj_le) : '—'),
              },
            ]}
            lignes={detail.etapes || []}
            cleLigne={(e) => `${e.rang}-${e.action}`}
          />
          {detail.places?.length > 0 && (
            <>
              <hr className="separateur" />
              <h3>Places suivies, telles que les stations les voient</h3>
              <Tableau
                colonnes={[
                  { cle: 'code', titre: 'Code', classe: 'mono-cell' },
                  { cle: 'station_id', titre: 'Station' },
                  { cle: 'etat_connu', titre: 'État', rendu: (p) => <Etiquette>{p.etat_connu}</Etiquette> },
                  {
                    cle: 'expire_le',
                    titre: 'Expire le',
                    rendu: (p) => (p.expire_le ? horodatage(p.expire_le) : '—'),
                  },
                ]}
                lignes={detail.places}
                cleLigne={(p) => p.code}
              />
            </>
          )}
          {detail.appels?.length > 0 && (
            <>
              <hr className="separateur" />
              <h3>Appels émis pour ce workflow</h3>
              <Tableau
                colonnes={[
                  { cle: 'horodatage', titre: 'Heure', rendu: (a) => heure(a.horodatage) },
                  { cle: 'protocole', titre: 'Proto.', rendu: (a) => <Etiquette>{a.protocole}</Etiquette> },
                  { cle: 'station_id', titre: 'Station' },
                  { cle: 'operation', titre: 'Opération' },
                  { cle: 'duree_ms', titre: 'Durée', classe: 'num', rendu: (a) => `${a.duree_ms} ms` },
                  {
                    cle: 'succes',
                    titre: 'Résultat',
                    rendu: (a) => (
                      <Etiquette ton={a.succes ? 'ok' : 'risque'}>
                        {a.succes ? 'succès' : a.cause}
                      </Etiquette>
                    ),
                  },
                ]}
                lignes={detail.appels}
                cleLigne={(a, i) => `${a.horodatage}-${i}`}
              />
            </>
          )}
          <Brut titre="Workflow complet" valeur={detail} />
        </Cadre>
      )}
    </>
  )
}

/* ------------------------------------------------- événements et demande */
function EvenementsEtDemande() {
  const evenements = useRessource(
    () => plateforme.get('/supervision/evenements', { parametres: { limite: 30 } }),
    [],
    { intervalle: 15000 },
  )
  const statsEvenements = useRessource(
    () => plateforme.get('/supervision/evenements/statistiques'),
    [],
    { intervalle: 15000 },
  )
  const demande = useRessource(() => plateforme.get('/supervision/demande'), [])
  const renforcer = useRessource(
    () => plateforme.get('/supervision/demande/liaisons-a-renforcer'),
    [],
  )

  return (
    <>
      <Cadre
        titre="Événements reçus des stations"
        sous_titre="Les stations livrent leurs événements par Webhook, avec réémission. La livraison est « au moins une fois » : le récepteur dédoublonne, et compte les doublons plutôt que de les cacher."
        outils={
          <Bouton
            variante="petit"
            onClick={() => {
              evenements.recharger().catch(() => {})
              statsEvenements.recharger().catch(() => {})
            }}
          >
            Actualiser
          </Bouton>
        }
      >
        {statsEvenements.donnees && (
          <>
            <div className="indicateurs">
              <Indicateur titre="Événements reçus" valeur={statsEvenements.donnees.evenements_recus} />
              <Indicateur
                titre="Doublons ignorés"
                valeur={statsEvenements.donnees.livraisons_dupliquees_ignorees}
                precision="Réémissions légitimes des stations."
              />
              <Indicateur titre="Non traités" valeur={statsEvenements.donnees.non_traites} />
            </div>
            <p className="fraicheur">{statsEvenements.donnees.garantie_livraison}</p>
          </>
        )}
        <Tableau
          colonnes={[
            { cle: 'recu_le', titre: 'Reçu le', rendu: (e) => horodatage(e.recu_le) },
            { cle: 'station_id', titre: 'Station' },
            { cle: 'type', titre: 'Type' },
            { cle: 'event_id', titre: 'Identifiant', classe: 'mono-cell' },
            {
              cle: 'livraisons_supplementaires',
              titre: 'Livraisons en double',
              classe: 'num',
            },
            {
              cle: 'correlation_id',
              titre: 'Corrélation',
              classe: 'mono-cell',
              rendu: (e) => e.correlation_id || '—',
            },
            {
              cle: 'payload',
              titre: 'Charge',
              rendu: (e) => <Brut titre="données" valeur={e.payload} />,
            },
          ]}
          lignes={evenements.donnees?.evenements || []}
          cleLigne={(e) => e.event_id}
          vide="Aucun événement reçu."
        />
      </Cadre>

      <Cadre
        titre="Demande observée"
        sous_titre="Comptages directs des recherches et des intentions non satisfaites. Aucune prédiction : seulement ce qui a été demandé."
      >
        <EtatChargement ressource={demande} libelle="Analyse" />
        {demande.donnees && (
          <>
            <div className="indicateurs">
              <Indicateur titre="Recherches" valeur={demande.donnees.recherches} />
              <Indicateur titre="Satisfaites" valeur={demande.donnees.satisfaites} />
              <Indicateur titre="Non satisfaites" valeur={demande.donnees.non_satisfaites} />
              <Indicateur
                titre="Taux de satisfaction"
                valeur={
                  demande.donnees.taux_satisfaction === null
                    ? null
                    : `${Math.round(demande.donnees.taux_satisfaction * 1000) / 10} %`
                }
                precision={
                  demande.donnees.significatif
                    ? `au-delà du seuil de ${demande.donnees.seuil_significatif} observations`
                    : `moins de ${demande.donnees.seuil_significatif} observations : à prendre avec prudence`
                }
              />
            </div>
            <hr className="separateur" />
            <Tableau
              colonnes={[
                {
                  cle: 'liaison',
                  titre: 'Liaison',
                  rendu: (l) => `${l.ville_depart} → ${l.ville_arrivee}`,
                },
                { cle: 'recherches', titre: 'Recherches', classe: 'num' },
                { cle: 'satisfaites', titre: 'Satisfaites', classe: 'num' },
                {
                  cle: 'sans_resultat',
                  titre: 'Sans résultat',
                  classe: 'num',
                  rendu: (l) => l.recherches - l.satisfaites,
                },
                { cle: 'places_demandees', titre: 'Places demandées', classe: 'num' },
                {
                  cle: 'taux_satisfaction',
                  titre: 'Taux',
                  classe: 'num',
                  rendu: (l) =>
                    l.taux_satisfaction === null || l.taux_satisfaction === undefined
                      ? '—'
                      : `${Math.round(l.taux_satisfaction * 1000) / 10} %`,
                },
                {
                  cle: 'duree_moyenne_ms',
                  titre: 'Durée moyenne',
                  classe: 'num',
                  rendu: (l) =>
                    l.duree_moyenne_ms === null || l.duree_moyenne_ms === undefined
                      ? '—'
                      : `${l.duree_moyenne_ms} ms`,
                },
              ]}
              lignes={demande.donnees.liaisons_recherchees || []}
              cleLigne={(l) => `${l.ville_depart}-${l.ville_arrivee}`}
              vide="Aucune recherche enregistrée."
            />
            {demande.donnees.demande_non_satisfaite?.length > 0 && (
              <>
                <h3>Intentions déclarées faute d’offre</h3>
                <Tableau
                  colonnes={[
                    {
                      cle: 'liaison',
                      titre: 'Liaison',
                      rendu: (l) => `${l.ville_depart} → ${l.ville_arrivee}`,
                    },
                    { cle: 'intentions', titre: 'Intentions', classe: 'num' },
                    { cle: 'places', titre: 'Places', classe: 'num' },
                  ]}
                  lignes={demande.donnees.demande_non_satisfaite}
                  cleLigne={(l) => `${l.ville_depart}-${l.ville_arrivee}`}
                />
                {demande.donnees.motifs && (
                  <p className="fraicheur">
                    Motifs déclarés :{' '}
                    {Object.entries(demande.donnees.motifs)
                      .map(([motif, nombre]) => `${motif} : ${nombre}`)
                      .join(' · ')}
                  </p>
                )}
              </>
            )}
            <p className="fraicheur">{demande.donnees.methode}</p>
          </>
        )}
        {renforcer.donnees?.liaisons?.length > 0 && (
          <>
            <hr className="separateur" />
            <h3>Liaisons à renforcer</h3>
            <Tableau
              colonnes={[
                {
                  cle: 'liaison',
                  titre: 'Liaison',
                  rendu: (l) => `${l.ville_depart} → ${l.ville_arrivee}`,
                },
                {
                  cle: 'intentions_non_satisfaites',
                  titre: 'Intentions non satisfaites',
                  classe: 'num',
                },
                { cle: 'places_demandees', titre: 'Places demandées', classe: 'num' },
                { cle: 'recherches', titre: 'Recherches', classe: 'num' },
                {
                  cle: 'part_non_satisfaite',
                  titre: 'Intentions par recherche',
                  classe: 'num',
                  rendu: (l) =>
                    l.part_non_satisfaite === null || l.part_non_satisfaite === undefined
                      ? '—'
                      : l.part_non_satisfaite,
                },
              ]}
              lignes={renforcer.donnees.liaisons}
              cleLigne={(l) => `${l.ville_depart}-${l.ville_arrivee}`}
            />
            <p className="fraicheur">
              {renforcer.donnees.methode} Seuil retenu :{' '}
              {renforcer.donnees.minimum_intentions} intention(s).
            </p>
          </>
        )}
      </Cadre>
    </>
  )
}

/* ------------------------------------------------------------ exploitation */
function Exploitation() {
  const [cleAdmin, setCleAdmin] = useState('')
  const [reference, setReference] = useState('')
  const [vitesse, setVitesse] = useState(1)
  const [propager, setPropager] = useState(true)
  const [message, setMessage] = useState(null)
  const [resultat, setResultat] = useState(null)

  const horloge = useRessource(
    () => (cleAdmin ? plateforme.get('/admin/horloge', { cleApi: cleAdmin }) : Promise.resolve(null)),
    [cleAdmin],
    { auto: false },
  )

  const executer = useCallback(
    async (libelle, promesse) => {
      setMessage(null)
      setResultat(null)
      try {
        const reponse = await promesse
        setMessage({ ton: 'succes', texte: `${libelle} : opération effectuée.` })
        setResultat(reponse)
      } catch (exception) {
        setMessage({ ton: 'erreur', texte: `${libelle} — ${exception.message}` })
      }
    },
    [],
  )

  const options = { cleApi: cleAdmin }

  return (
    <Cadre
      titre="Exploitation et temps simulé"
      sous_titre="Opérations protégées par la clé d'administration. Le temps simulé est propagé aux stations par leurs propres opérations d'administration — la plateforme n'écrit jamais dans leurs bases."
    >
      <Champ
        libelle="Clé d’administration de la plateforme"
        aide="Lue depuis la variable d’environnement LC_CLE_ADMIN côté serveur ; elle n’est pas stockée par cette page."
      >
        <input
          type="password"
          value={cleAdmin}
          onChange={(e) => setCleAdmin(e.target.value)}
          size={40}
        />
      </Champ>

      {message && <Info ton={message.ton}>{message.texte}</Info>}

      <div className="ligne-champs">
        <Champ libelle="Référence de temps simulée" aide="Date ISO-8601 ; vide = horloge réelle.">
          <input
            value={reference}
            onChange={(e) => setReference(e.target.value)}
            placeholder="2026-07-15T06:30:00Z"
            size={24}
          />
        </Champ>
        <Champ libelle="Vitesse">
          <input
            type="number"
            min={0.1}
            step={0.1}
            value={vitesse}
            onChange={(e) => setVitesse(Number(e.target.value))}
          />
        </Champ>
        <Champ libelle=" ">
          <label className="pastille" style={{ gap: '0.4rem' }}>
            <input
              type="checkbox"
              checked={propager}
              onChange={(e) => setPropager(e.target.checked)}
            />
            propager aux stations
          </label>
        </Champ>
        <Bouton
          disabled={!cleAdmin}
          onClick={() =>
            executer(
              'Réglage de l’horloge',
              plateforme.post(
                '/admin/horloge',
                {
                  reference_simulee: reference.trim() || null,
                  vitesse,
                  propager,
                },
                options,
              ),
            )
          }
        >
          Régler l’horloge
        </Bouton>
        <Bouton
          variante="discret"
          disabled={!cleAdmin}
          onClick={() => horloge.recharger().catch(() => {})}
        >
          Lire l’horloge
        </Bouton>
      </div>

      {horloge.donnees && (
        <div className="indicateurs">
          <Indicateur titre="Mode" valeur={horloge.donnees.mode} />
          <Indicateur titre="Vitesse" valeur={horloge.donnees.vitesse} />
          <Indicateur titre="Maintenant" valeur={horodatage(horloge.donnees.maintenant)} />
        </div>
      )}

      <hr className="separateur" />
      <div className="rangee">
        <Bouton
          variante="discret"
          disabled={!cleAdmin}
          onClick={() =>
            executer(
              'Balayage des échéances',
              plateforme.post('/admin/balayer-echeances', null, options),
            )
          }
        >
          Balayer les échéances de workflow
        </Bouton>
        <Bouton
          variante="discret"
          disabled={!cleAdmin}
          onClick={() =>
            executer(
              'Reprise des compensations',
              plateforme.post('/admin/rejouer-compensations', null, options),
            )
          }
        >
          Reprendre les compensations différées
        </Bouton>
        <Bouton
          variante="discret"
          disabled={!cleAdmin}
          onClick={() =>
            executer(
              'Rafraîchissement des places',
              plateforme.post('/admin/rafraichir-places', null, options),
            )
          }
        >
          Réinterroger les stations sur les places
        </Bouton>
        <Bouton
          variante="discret"
          disabled={!cleAdmin}
          onClick={() =>
            executer(
              'Balayage des expirations en station',
              plateforme.post('/admin/stations/balayer-expirations', null, options),
            )
          }
        >
          Demander aux stations de balayer leurs expirations
        </Bouton>
        <Bouton
          variante="discret"
          disabled={!cleAdmin}
          onClick={() => executer('Reprise des workflows', plateforme.post('/admin/reprendre', null, options))}
        >
          Relancer la reprise
        </Bouton>
        <Bouton
          variante="discret"
          disabled={!cleAdmin}
          onClick={() =>
            executer('Reconstruction du graphe', plateforme.post('/admin/graphe/invalider', null, options))
          }
        >
          Forcer la reconstruction du graphe
        </Bouton>
      </div>

      {resultat && <Brut titre="Réponse de la dernière opération" valeur={resultat} />}
    </Cadre>
  )
}

/* ------------------------------------------------------------------ espace */
const VUES = [
  ['direct', 'En direct'],
  ['sante', 'Santé et catalogue'],
  ['contrats', 'Contrats publiés'],
  ['journal', 'Journal des appels'],
  ['trace', 'Trace d’une corrélation'],
  ['saga', 'Orchestration Saga'],
  ['evenements', 'Événements et demande'],
  ['exploitation', 'Exploitation'],
]

export default function EspaceTechnique() {
  const [vue, setVue] = useState('direct')

  return (
    <>
      <Cadre
        titre="Tableau de bord technique"
        sous_titre="Les chiffres de cet écran sont mesurés sur les appels réellement émis. Aucune valeur n'est simulée pour l'affichage."
        outils={
          <div className="rangee">
            {VUES.map(([cle, libelle]) => (
              <Bouton
                key={cle}
                variante={vue === cle ? 'normal' : 'petit'}
                onClick={() => setVue(cle)}
              >
                {libelle}
              </Bouton>
            ))}
          </div>
        }
      >
        <p style={{ margin: 0 }}>
          LouageConnect consomme un service <Etiquette>SOAP</Etiquette> (station de Gafsa, décrit
          par un WSDL) et un service <Etiquette>REST</Etiquette> (station de Sfax, décrit en
          OpenAPI), puis publie son propre service REST à destination de ces interfaces. Les deux
          stations livrent leurs événements par Webhook, et la plateforme rediffuse aux
          navigateurs par WebSocket.
        </p>
      </Cadre>

      {vue === 'direct' && <FluxAppels />}
      {vue === 'sante' && <Sante />}
      {vue === 'contrats' && <Contrats />}
      {vue === 'journal' && <Journal />}
      {vue === 'trace' && <Trace />}
      {vue === 'saga' && <Workflows />}
      {vue === 'evenements' && <EvenementsEtDemande />}
      {vue === 'exploitation' && <Exploitation />}
    </>
  )
}
