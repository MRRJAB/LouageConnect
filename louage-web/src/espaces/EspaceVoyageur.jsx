// Espace voyageur : chercher un itinéraire, réserver, suivre son voyage.
//
// Cet espace ne parle qu'à la plateforme LouageConnect. C'est elle qui
// interroge les stations : l'interface ne connaît ni SOAP, ni les adresses
// des stations. Elle affiche en revanche quelle station détient chaque place,
// car le voyageur doit savoir à quel guichet se présenter.

import { useCallback, useMemo, useState } from 'react'
import { plateforme, adresseTempsReel } from '../api/services.js'
import { nouvelleCorrelation } from '../api/client.js'
import { useRessource, useSession, useTempsReel } from '../hooks.js'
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
  dinars,
  heure,
  horodatage,
  minutes,
} from '../composants.jsx'

const TRIS = [
  ['EQUILIBRE', 'Équilibré'],
  ['RAPIDE', 'Le plus rapide'],
  ['ECONOMIQUE', 'Le moins cher'],
  ['ATTENTE', 'La plus courte attente'],
  ['DIRECT', 'Direct de préférence'],
]

const EXPLICATION_GARANTIE = {
  RESERVABLE: 'Toutes les places peuvent être bloquées maintenant par la plateforme.',
  ESTIME:
    "Une partie du voyage repose sur une estimation de la station : le départ n'est pas garanti.",
  NON_GARANTI:
    "Aucune place n'est actuellement réservable en ligne sur au moins un segment.",
}

/** États dans lesquels une station détient encore la place. */
const PLACES_DETENUES = ['TEMPORAIRE', 'CONFIRMEE', 'CHECK_IN_EFFECTUE']

/* ------------------------------------------------------------------ compte */
function Connexion({ surConnexion, avertissement = null }) {
  const [mode, setMode] = useState('connexion')
  const [formulaire, setFormulaire] = useState({
    identifiant: '',
    mot_de_passe: '',
    nom_complet: '',
    telephone: '',
  })
  const [erreur, setErreur] = useState(null)
  const [enCours, setEnCours] = useState(false)

  const modifier = (cle) => (evenement) =>
    setFormulaire((ancien) => ({ ...ancien, [cle]: evenement.target.value }))

  const envoyer = async (evenement) => {
    evenement.preventDefault()
    setErreur(null)
    setEnCours(true)
    try {
      const corps =
        mode === 'connexion'
          ? { identifiant: formulaire.identifiant, mot_de_passe: formulaire.mot_de_passe }
          : {
              identifiant: formulaire.identifiant,
              mot_de_passe: formulaire.mot_de_passe,
              nom_complet: formulaire.nom_complet,
              telephone: formulaire.telephone || null,
            }
      const reponse = await plateforme.post(
        mode === 'connexion' ? '/connexion' : '/inscription',
        corps,
      )
      surConnexion(reponse)
    } catch (exception) {
      setErreur(exception)
    } finally {
      setEnCours(false)
    }
  }

  return (
    <Cadre
      titre={mode === 'connexion' ? 'Se connecter' : 'Créer un compte voyageur'}
      sous_titre="Le compte est tenu par la plateforme. Les stations, elles, ne connaissent que le nom du passager inscrit sur la place."
      outils={
        <Bouton
          variante="discret"
          onClick={() => setMode(mode === 'connexion' ? 'inscription' : 'connexion')}
        >
          {mode === 'connexion' ? 'Pas encore de compte ?' : 'J’ai déjà un compte'}
        </Bouton>
      }
    >
      {avertissement ? <Info>{avertissement}</Info> : null}
      <Erreur erreur={erreur} />
      <form onSubmit={envoyer}>
        <Champ libelle="Identifiant">
          <input
            value={formulaire.identifiant}
            onChange={modifier('identifiant')}
            required
            minLength={mode === 'inscription' ? 3 : 2}
            autoComplete="username"
          />
        </Champ>
        {mode === 'inscription' && (
          <>
            <Champ libelle="Nom complet">
              <input value={formulaire.nom_complet} onChange={modifier('nom_complet')} required minLength={2} />
            </Champ>
            <Champ libelle="Téléphone" aide="Facultatif ; transmis à la station avec la réservation.">
              <input value={formulaire.telephone} onChange={modifier('telephone')} />
            </Champ>
          </>
        )}
        <Champ libelle="Mot de passe" aide={mode === 'inscription' ? 'Six caractères au minimum.' : undefined}>
          <input
            type="password"
            value={formulaire.mot_de_passe}
            onChange={modifier('mot_de_passe')}
            required
            minLength={mode === 'inscription' ? 6 : 4}
            autoComplete={mode === 'inscription' ? 'new-password' : 'current-password'}
          />
        </Champ>
        <button type="submit" className="bouton" disabled={enCours}>
          {enCours ? 'Appel du service…' : mode === 'connexion' ? 'Se connecter' : 'Créer le compte'}
        </button>
      </form>
    </Cadre>
  )
}

/* ------------------------------------------------------------- itinéraires */
function Segment({ segment }) {
  const classe = segment.protocole === 'SOAP' ? 'segment segment--soap' : 'segment segment--rest'
  return (
    <div className={classe}>
      <div className="segment__titre">
        <span>
          {segment.rang}. {segment.ville_depart} → {segment.ville_arrivee}
        </span>
        <Etiquette>{segment.protocole}</Etiquette>
        <Etiquette ton="neutre">{segment.station_id}</Etiquette>
        {segment.louage_id ? (
          <span className="mono" title="Identifiant global du louage, préfixé par sa station">
            {segment.louage_id}
          </span>
        ) : (
          <Etiquette ton="risque">aucun louage réservable</Etiquette>
        )}
      </div>
      <div className="segment__detail">
        {minutes(segment.duree_minutes)} de route · {dinars(segment.tarif_dt)}
        {segment.places_reservables !== null && segment.places_reservables !== undefined
          ? ` · ${segment.places_reservables} place(s) réservable(s) en ligne`
          : ''}
        {segment.etat_louage ? ` · louage ${segment.etat_louage}` : ''}
      </div>
      {segment.attente_minutes !== null && segment.attente_minutes !== undefined ? (
        <div className="segment__detail">
          {/* Sur une correspondance, le louage proposé sera parti avant
              l'arrivée du voyageur : le délai annoncé est celui du louage
              suivant, compté depuis maintenant. Le dire évite de le lire
              comme une attente à quai. */}
          {segment.estimation_du_louage_suivant
            ? 'Départ estimé du louage suivant, dans '
            : 'Attente estimée par la station : '}
          <b>{minutes(segment.attente_minutes)}</b>
          {segment.attente_min_minutes !== null && segment.attente_min_minutes !== undefined
            ? ` (entre ${minutes(segment.attente_min_minutes)} et ${minutes(segment.attente_max_minutes)})`
            : ''}
          {segment.qualite_estimation ? (
            <>
              {' '}
              <Etiquette
                ton={
                  segment.qualite_estimation === 'BONNE'
                    ? 'ok'
                    : segment.qualite_estimation === 'FAIBLE'
                      ? 'risque'
                      : 'attention'
                }
                titre={segment.explication_estimation}
              >
                estimation {segment.qualite_estimation.toLowerCase()}
              </Etiquette>
            </>
          ) : null}
        </div>
      ) : (
        <div className="segment__detail">
          Attente non estimable par la station : {segment.explication_estimation || 'données insuffisantes'}
        </div>
      )}
    </div>
  )
}

function Itineraire({ itineraire, retenu, surChoix, surReservation, enCours, connecte }) {
  return (
    <article className={retenu ? 'itineraire itineraire--retenu' : 'itineraire'}>
      <header className="itineraire__entete">
        <span className="itineraire__trajet">
          {itineraire.ville_depart} → {itineraire.ville_arrivee}
        </span>
        <span className="rangee">
          <Etiquette ton="neutre">{itineraire.type === 'DIRECT' ? 'direct' : '1 correspondance'}</Etiquette>
          <Etiquette titre={EXPLICATION_GARANTIE[itineraire.garantie]}>{itineraire.garantie}</Etiquette>
        </span>
      </header>

      <div className="itineraire__chiffres">
        <span>
          Tarif total <b>{dinars(itineraire.tarif_total_dt)}</b>
        </span>
        <span>
          Route <b>{minutes(itineraire.duree_trajet_minutes)}</b>
        </span>
        <span>
          Attente avant départ{' '}
          <b>
            {itineraire.attente_initiale_minutes === null
              ? 'non estimée'
              : minutes(itineraire.attente_initiale_minutes)}
          </b>
        </span>
        <span>
          Bout en bout{' '}
          <b>
            {itineraire.duree_totale_minutes === null ? 'inconnu' : minutes(itineraire.duree_totale_minutes)}
          </b>
        </span>
        <span>
          {itineraire.distance_totale_km} km · stations {itineraire.stations.join(' + ')}
        </span>
      </div>

      {itineraire.segments.map((segment) => (
        <Segment key={segment.rang} segment={segment} />
      ))}

      {itineraire.correspondance && (
        <div className="correspondance">
          <b>Correspondance à {itineraire.correspondance.ville}</b>{' '}
          <Etiquette>{itineraire.correspondance.faisabilite}</Etiquette>
          <div>{itineraire.correspondance.explication}</div>
          <div className="segment__detail">
            Arrivée station {itineraire.correspondance.station_arrivee} → départ station{' '}
            {itineraire.correspondance.station_depart}
            {itineraire.correspondance.marge_minutes !== null
              ? ` · marge ${minutes(itineraire.correspondance.marge_minutes)}`
              : ''}
          </div>
        </div>
      )}

      {itineraire.avertissements?.length > 0 && (
        <ul className="avertissements">
          {itineraire.avertissements.map((texte, index) => (
            <li key={index}>{texte}</li>
          ))}
        </ul>
      )}

      <div className="rangee" style={{ marginTop: '0.6rem' }}>
        <Bouton variante="discret" onClick={() => surChoix(itineraire)}>
          {retenu ? 'Itinéraire retenu' : 'Retenir cet itinéraire'}
        </Bouton>
        <Bouton
          onClick={() => surReservation(itineraire)}
          disabled={!itineraire.reservable_integralement || enCours || !connecte}
          title={
            !connecte
              ? 'Connectez-vous pour réserver.'
              : itineraire.reservable_integralement
                ? 'La plateforme va bloquer puis confirmer une place dans chaque station.'
                : "Aucune place n'est réservable en ligne sur au moins un segment."
          }
          // Sans aria-label, le title deviendrait le nom accessible du bouton :
          // une aide technique serait annoncée à la place de l'action.
          aria-label={enCours ? 'Orchestration en cours' : 'Réserver cet itinéraire'}
        >
          {enCours ? 'Orchestration en cours…' : 'Réserver'}
        </Bouton>
        <Brut titre="Itinéraire tel que la plateforme l'a renvoyé" valeur={itineraire} />
      </div>
    </article>
  )
}

/* ------------------------------------------------------------- réservation */
function Workflow({ workflow }) {
  if (!workflow) return null
  const etapes = workflow.etapes || []
  return (
    <Cadre
      titre="Orchestration de la réservation"
      sous_titre={`Workflow ${workflow.id} — corrélation ${workflow.correlation_id}. Chaque étape est un appel réel à une station.`}
    >
      <div className="rangee" style={{ marginBottom: '0.6rem' }}>
        <Etiquette>{workflow.etat}</Etiquette>
        {workflow.compensation_etat ? (
          <Etiquette ton="attention">compensation {workflow.compensation_etat}</Etiquette>
        ) : null}
        {/* Une place annulée ou expirée n'est plus détenue : compter toutes
            les lignes donnerait un décompte faux après une annulation. */}
        <span className="pastille">
          {(workflow.reservations || []).filter((r) => PLACES_DETENUES.includes(r.etat)).length}{' '}
          place(s) détenue(s) par les stations
        </span>
      </div>

      {workflow.echec && (
        <Erreur>
          <strong>{workflow.echec.code} — </strong>
          {workflow.echec.message}
        </Erreur>
      )}

      <Tableau
        colonnes={[
          { cle: 'rang', titre: 'Rang', classe: 'num' },
          { cle: 'action', titre: 'Action' },
          { cle: 'station_id', titre: 'Station' },
          { cle: 'etat', titre: 'État', rendu: (e) => <Etiquette>{e.etat}</Etiquette> },
          {
            cle: 'reference_station',
            titre: 'Référence rendue par la station',
            classe: 'mono-cell',
            rendu: (e) => e.reference_station || '—',
          },
          {
            cle: 'compensation',
            titre: 'Compensation prévue',
            rendu: (e) => e.compensation || '—',
          },
          {
            cle: 'cle_idempotence',
            titre: "Clé d'idempotence",
            classe: 'mono-cell',
            rendu: (e) => e.cle_idempotence || '—',
          },
          {
            cle: 'tentatives',
            titre: 'Tent.',
            classe: 'num',
            rendu: (e) => e.tentatives ?? '—',
          },
        ]}
        lignes={etapes}
        cleLigne={(e) => `${e.rang}-${e.action}`}
        vide="Aucune étape enregistrée."
      />

      {workflow.resultat?.reservations?.length > 0 && (
        <>
          <hr className="separateur" />
          <h3>Places obtenues, et leur état chez la station</h3>
          <Tableau
            colonnes={[
              { cle: 'segment', titre: 'Segment', classe: 'num' },
              { cle: 'code', titre: 'Code', classe: 'mono-cell' },
              { cle: 'station_id', titre: 'Station' },
              {
                cle: 'protocole',
                titre: 'Protocole',
                rendu: (p) => <Etiquette>{p.protocole}</Etiquette>,
              },
              {
                cle: 'trajet',
                titre: 'Trajet',
                rendu: (p) => `${p.ville_depart} → ${p.ville_arrivee}`,
              },
              {
                cle: 'etat_connu',
                titre: 'État',
                rendu: (p) => <Etiquette>{p.etat_connu}</Etiquette>,
              },
              {
                cle: 'tarif_total_dt',
                titre: 'Tarif',
                classe: 'num',
                rendu: (p) => dinars(p.tarif_total_dt),
              },
            ]}
            lignes={workflow.resultat.reservations}
            cleLigne={(p) => p.code}
          />
          <p className="fraicheur">{workflow.resultat.coherence}</p>
        </>
      )}
      <Brut titre="Workflow complet renvoyé par la plateforme" valeur={workflow} />
    </Cadre>
  )
}

/* ------------------------------------------------------------- mes voyages */
function MesVoyages({ session, workflowCourant, surWorkflow, rafraichissement = 0 }) {
  const jeton = session.access_token
  // `rafraichissement` change après chaque réservation : la liste est
  // redemandée au service plutôt que recopiée depuis la réponse, pour que
  // ce qui s'affiche vienne toujours d'un appel.
  const voyages = useRessource(
    () => plateforme.get('/voyages', { jeton, parametres: { limite: 20 } }),
    [jeton, rafraichissement],
  )
  const [action, setAction] = useState({ etat: null, message: null })

  const agir = async (promesse, succes) => {
    setAction({ etat: 'en-cours', message: null })
    try {
      const resultat = await promesse
      setAction({ etat: 'succes', message: succes })
      await voyages.recharger().catch(() => {})
      return resultat
    } catch (exception) {
      setAction({ etat: 'erreur', message: exception.message })
      return null
    }
  }

  const ouvrir = async (workflowId) => {
    const detail = await agir(
      plateforme.get(`/voyages/${workflowId}`, { jeton, parametres: { rafraichir: true } }),
      'État des places revérifié auprès des stations.',
    )
    if (detail) surWorkflow(detail)
  }

  const annuler = async (workflowId) => {
    const resultat = await agir(
      plateforme.supprimer(`/voyages/${workflowId}`, {
        jeton,
        parametres: { motif: 'annulation depuis l’espace voyageur' },
      }),
      'Annulation demandée : la plateforme a rendu les places aux stations.',
    )
    if (resultat) surWorkflow(resultat)
  }

  const confirmer = async (workflowId) => {
    const resultat = await agir(
      plateforme.post(`/voyages/${workflowId}/confirmer`, null, { jeton }),
      'Places confirmées auprès des stations.',
    )
    if (resultat) surWorkflow(resultat)
  }

  const checkIn = async (code) => {
    await agir(
      plateforme.post(`/reservations/${code}/check-in`, null, {
        jeton,
        correlation: nouvelleCorrelation('checkin'),
      }),
      `Présence enregistrée par la station pour la place ${code}.`,
    )
  }

  return (
    <Cadre
      titre="Mes voyages"
      sous_titre="Les états affichés viennent d'être redemandés aux stations : la plateforme ne se fie pas à sa seule mémoire."
      outils={
        <Bouton variante="petit" onClick={() => voyages.recharger().catch(() => {})}>
          Actualiser
        </Bouton>
      }
    >
      <EtatChargement ressource={voyages} libelle="Voyages" />
      {action.message && (
        <Info ton={action.etat === 'erreur' ? 'erreur' : 'succes'}>{action.message}</Info>
      )}
      <Tableau
        colonnes={[
          {
            cle: 'trajet',
            titre: 'Trajet',
            rendu: (v) => (
              <>
                <div>
                  <b>
                    {v.ville_depart} → {v.ville_arrivee}
                  </b>
                </div>
                <div className="segment__detail">
                  {v.nb_segments} segment(s) · {v.nb_places} place(s) · {dinars(v.tarif_total_dt)}
                </div>
              </>
            ),
          },
          { cle: 'etat', titre: 'État', rendu: (v) => <Etiquette>{v.etat}</Etiquette> },
          {
            cle: 'places',
            titre: 'Places',
            // Un voyage qui ne détient plus de place (annulé, échoué, expiré)
            // n'a plus de présence à signaler : le code reste lisible, mais
            // le bouton disparaît au lieu de provoquer un refus de la station.
            rendu: (v) =>
              v.codes.length === 0 ? (
                '—'
              ) : (
                <div className="rangee">
                  {v.codes.map((code) =>
                    v.annulable ? (
                      <Bouton
                        key={code}
                        variante="petit"
                        onClick={() => checkIn(code)}
                        title="Signaler ma présence à la station"
                        aria-label={`Check-in de la réservation ${code}`}
                      >
                        {code}
                      </Bouton>
                    ) : (
                      <span key={code} className="mono">
                        {code}
                      </span>
                    ),
                  )}
                </div>
              ),
          },
          { cle: 'stations', titre: 'Stations', rendu: (v) => v.stations.join(', ') },
          { cle: 'cree_le', titre: 'Créé le', rendu: (v) => horodatage(v.cree_le) },
          {
            cle: 'actions',
            titre: 'Actions',
            rendu: (v) => (
              <div className="rangee">
                <Bouton variante="petit" onClick={() => ouvrir(v.workflow_id)}>
                  Détail
                </Bouton>
                {v.etat === 'PLACES_BLOQUEES' && (
                  <Bouton variante="petit" onClick={() => confirmer(v.workflow_id)}>
                    Confirmer
                  </Bouton>
                )}
                {/* `termine` dit que l'orchestration n'a plus d'étape ;
                    `annulable` dit que des places sont encore détenues par
                    les stations. Un voyage confirmé est l'un et l'autre. */}
                {v.annulable && (
                  <Bouton
                    variante="petit"
                    onClick={() => annuler(v.workflow_id)}
                    aria-label={`Annuler le voyage ${v.ville_depart} vers ${v.ville_arrivee}`}
                  >
                    Annuler
                  </Bouton>
                )}
              </div>
            ),
          },
        ]}
        lignes={voyages.donnees?.voyages || []}
        cleLigne={(v) => v.workflow_id}
        vide="Aucun voyage pour le moment."
      />
      {workflowCourant && (
        <>
          <hr className="separateur" />
          <Workflow workflow={workflowCourant} />
        </>
      )}
    </Cadre>
  )
}

/* ----------------------------------------------------------- notifications */
function Notifications({ session, rafraichissement = 0 }) {
  const jeton = session.access_token
  const liste = useRessource(
    () => plateforme.get('/notifications', { jeton, parametres: { limite: 40 } }),
    [jeton, rafraichissement],
  )

  const rattraper = useCallback(
    async (dernierId) => {
      const reponse = await plateforme.get('/notifications/manquees', {
        jeton,
        parametres: { dernier_id: dernierId },
      })
      liste.recharger().catch(() => {})
      return reponse.notifications
    },
    [jeton, liste],
  )

  const canal = useTempsReel(adresseTempsReel('voyageur'), { surRattrapage: rattraper })

  const marquerLue = async (id) => {
    await plateforme.post(`/notifications/${id}/lue`, null, { jeton }).catch(() => {})
    liste.recharger().catch(() => {})
  }

  const direct = canal.messages.filter((m) => m.type === 'NOTIFICATION')

  return (
    <Cadre
      titre="Notifications"
      sous_titre="Diffusées en direct par WebSocket, mais persistées d'abord : une coupure ne fait rien perdre."
      outils={
        <>
          <span className={`pastille pastille--${canal.etat.toLowerCase()}`}>
            canal {canal.etat.toLowerCase()}
            {canal.nbReconnexions > 0 ? ` · ${canal.nbReconnexions} reconnexion(s)` : ''}
          </span>
          <Bouton variante="petit" onClick={() => liste.recharger().catch(() => {})}>
            Actualiser
          </Bouton>
        </>
      }
    >
      <EtatChargement ressource={liste} libelle="Notifications" />
      {direct.length > 0 && (
        <>
          <h3>Reçues en direct dans cette session</h3>
          <div className="flux" style={{ maxHeight: '180px', marginBottom: '0.8rem' }}>
            {direct.map((message, index) => (
              <div
                key={index}
                className={message.rattrapee ? 'flux__ligne flux__ligne--rattrapee' : 'flux__ligne'}
              >
                <span className="flux__heure">{heure(message.horodatage)}</span>
                <Etiquette ton="neutre">{message.donnees?.type || '—'}</Etiquette>
                <span className="flux__texte">{message.donnees?.message}</span>
                <span className="flux__duree">{message.rattrapee ? 'rattrapée' : 'direct'}</span>
              </div>
            ))}
          </div>
        </>
      )}
      <ul className="liste-propre">
        {(liste.donnees?.notifications || []).map((notification) => (
          <li
            key={notification.id}
            className={notification.lu_le ? 'notification' : 'notification notification--non-lue'}
          >
            <div>
              <div className="notification__titre">
                <Etiquette ton="neutre">{notification.type}</Etiquette> {notification.titre}
              </div>
              <div className="notification__message">{notification.message}</div>
              <div className="segment__detail">
                {horodatage(notification.cree_le)}
                {notification.correlation_id ? ` · corrélation ${notification.correlation_id}` : ''}
              </div>
            </div>
            <div>
              {!notification.lu_le && (
                <Bouton variante="petit" onClick={() => marquerLue(notification.id)}>
                  Marquer lue
                </Bouton>
              )}
            </div>
          </li>
        ))}
      </ul>
      {(liste.donnees?.notifications || []).length === 0 && (
        <p className="vide">Aucune notification pour le moment.</p>
      )}
    </Cadre>
  )
}

/* ------------------------------------------------------------------ espace */
export default function EspaceVoyageur() {
  // Le jeton conservé par le navigateur est soumis à la plateforme avant
  // d'afficher l'espace : c'est elle qui dit s'il est encore accepté.
  const [session, ouvrirSession, fermerSession, etatSession] = useSession(
    'louageconnect.voyageur',
    { verifier: (enregistree) => plateforme.get('/moi', { jeton: enregistree.access_token }) },
  )
  const [formulaire, setFormulaire] = useState({
    depart: '',
    arrivee: '',
    places: 1,
    tri: 'EQUILIBRE',
    inclure_non_garantis: true,
    // Déplacement envisagé : vide par défaut, car une intention sans date
    // reste valable — elle compte alors seulement par liaison.
    date_souhaitee: '',
    creneau_souhaite: '',
  })
  const [resultat, setResultat] = useState(null)
  const [erreurRecherche, setErreurRecherche] = useState(null)
  const [rechercheEnCours, setRechercheEnCours] = useState(false)
  const [retenu, setRetenu] = useState(null)
  const [workflow, setWorkflow] = useState(null)
  const [erreurReservation, setErreurReservation] = useState(null)
  const [reservationEnCours, setReservationEnCours] = useState(false)
  const [messageIntention, setMessageIntention] = useState(null)
  // Incrémenté après toute action qui change l'état côté services : les
  // listes dépendantes se redemandent alors au lieu d'afficher un état
  // antérieur à l'action que l'utilisateur vient de faire.
  const [rafraichissement, setRafraichissement] = useState(0)

  const reseau = useRessource(() => plateforme.get('/reseau'), [])
  const villes = useMemo(() => reseau.donnees?.villes || [], [reseau.donnees])
  const departs = useMemo(() => reseau.donnees?.villes_de_depart || villes, [reseau.donnees, villes])

  const modifier = (cle) => (evenement) => {
    const valeur =
      evenement.target.type === 'checkbox' ? evenement.target.checked : evenement.target.value
    setFormulaire((ancien) => ({ ...ancien, [cle]: valeur }))
  }

  const chercher = async (evenement) => {
    evenement?.preventDefault()
    setErreurRecherche(null)
    setResultat(null)
    setRetenu(null)
    setMessageIntention(null)
    setRechercheEnCours(true)
    try {
      const reponse = await plateforme.post(
        '/recherche',
        {
          ville_depart: formulaire.depart,
          ville_arrivee: formulaire.arrivee,
          nb_places: Number(formulaire.places),
          tri: formulaire.tri,
          inclure_non_garantis: formulaire.inclure_non_garantis,
        },
        { correlation: nouvelleCorrelation('recherche') },
      )
      setResultat(reponse)
      if (reponse.itineraires.length > 0) setRetenu(reponse.itineraires[0])
    } catch (exception) {
      setErreurRecherche(exception)
    } finally {
      setRechercheEnCours(false)
    }
  }

  const reserver = async (itineraire) => {
    setErreurReservation(null)
    setReservationEnCours(true)
    try {
      const reponse = await plateforme.post(
        '/reservations',
        {
          itineraire,
          nom_passager: session.nom_complet,
          nb_places: Number(formulaire.places),
          telephone: null,
          confirmer: true,
        },
        {
          jeton: session.access_token,
          correlation: nouvelleCorrelation('reservation'),
          // Une clé d'idempotence par tentative de réservation : un double
          // clic ou un renvoi réseau ne crée pas deux voyages.
          cleIdempotence: `web-${itineraire.id}-${Date.now()}`,
        },
      )
      setWorkflow(reponse)
      setRafraichissement((valeur) => valeur + 1)
    } catch (exception) {
      setErreurReservation(exception)
      setRafraichissement((valeur) => valeur + 1)
      // Même en échec, la plateforme a enregistré un workflow compensé :
      // on le récupère pour montrer la compensation telle qu'elle s'est faite.
      if (exception.details?.workflow_id) {
        plateforme
          .get(`/voyages/${exception.details.workflow_id}`, { jeton: session.access_token })
          .then(setWorkflow)
          .catch(() => {})
      }
    } finally {
      setReservationEnCours(false)
    }
  }

  const declarerIntention = async () => {
    setMessageIntention(null)
    try {
      const reponse = await plateforme.post('/intentions', {
        ville_depart: formulaire.depart,
        ville_arrivee: formulaire.arrivee,
        nb_places: Number(formulaire.places),
        motif: resultat?.nb_itineraires === 0 ? 'AUCUNE_OFFRE' : 'ATTENTE_TROP_LONGUE',
        date_souhaitee: formulaire.date_souhaitee || null,
        creneau_souhaite:
          formulaire.creneau_souhaite === '' ? null : Number(formulaire.creneau_souhaite),
      })
      setMessageIntention(
        reponse.date_souhaitee
          ? `Intention enregistrée pour le ${reponse.date_souhaitee}` +
            (reponse.creneau_souhaite !== null
              ? ` vers ${String(reponse.creneau_souhaite).padStart(2, '0')} h.`
              : '.') +
            ' Les agents la verront dans la demande du créneau.'
          : 'Intention enregistrée sans date : elle comptera dans la demande de la liaison.',
      )
    } catch (exception) {
      setMessageIntention(exception.message)
    }
  }

  if (!session) {
    return (
      <div className="grille grille--2">
        <Connexion surConnexion={ouvrirSession} avertissement={etatSession.motifFermeture} />
        <Cadre titre="Ce que fait cet espace" discret>
          <p>
            L’espace voyageur n’interroge que la plateforme LouageConnect. C’est elle qui appelle
            les services Web des stations — SOAP pour Gafsa, REST pour Sfax — et qui orchestre une
            réservation couvrant plusieurs stations.
          </p>
          <p>
            Aucune donnée n’est stockée ici : le réseau, les disponibilités et les états de place
            affichés proviennent d’appels effectués au moment de l’affichage.
          </p>
        </Cadre>
      </div>
    )
  }

  return (
    <>
      <Cadre
        titre={`Bonjour ${session.nom_complet}`}
        sous_titre="Recherche, réservation et suivi passent tous par le service Web de la plateforme."
        outils={
          <Bouton variante="discret" onClick={fermerSession}>
            Se déconnecter
          </Bouton>
        }
      >
        <form onSubmit={chercher}>
          <div className="ligne-champs">
            <Champ libelle="Ville de départ">
              <select value={formulaire.depart} onChange={modifier('depart')} required>
                <option value="">— choisir —</option>
                {departs.map((ville) => (
                  <option key={ville} value={ville}>
                    {ville}
                  </option>
                ))}
              </select>
            </Champ>
            <Champ libelle="Ville d’arrivée">
              <select value={formulaire.arrivee} onChange={modifier('arrivee')} required>
                <option value="">— choisir —</option>
                {villes.map((ville) => (
                  <option key={ville} value={ville}>
                    {ville}
                  </option>
                ))}
              </select>
            </Champ>
            <Champ libelle="Places">
              <input
                type="number"
                min={1}
                max={4}
                value={formulaire.places}
                onChange={modifier('places')}
              />
            </Champ>
            <Champ libelle="Classement">
              <select value={formulaire.tri} onChange={modifier('tri')}>
                {TRIS.map(([valeur, libelle]) => (
                  <option key={valeur} value={valeur}>
                    {libelle}
                  </option>
                ))}
              </select>
            </Champ>
            <Champ libelle=" ">
              <label className="pastille" style={{ gap: '0.4rem' }}>
                <input
                  type="checkbox"
                  checked={formulaire.inclure_non_garantis}
                  onChange={modifier('inclure_non_garantis')}
                />
                inclure les itinéraires non garantis
              </label>
            </Champ>
            <button type="submit" className="bouton" disabled={rechercheEnCours}>
              {rechercheEnCours ? 'Appel des stations…' : 'Chercher'}
            </button>
          </div>
        </form>
        {reseau.erreur ? (
          <Erreur erreur={reseau.erreur} />
        ) : (
          <p className="fraicheur">
            {reseau.donnees
              ? `Réseau publié par ${reseau.donnees.stations_interrogees?.join(' et ')} : ` +
                `${reseau.donnees.nb_villes} villes, ${reseau.donnees.nb_trajets} liaisons ` +
                `(construit à ${heure(reseau.donnees.construit_le)}).`
              : 'Chargement du réseau…'}
            {reseau.donnees && Object.keys(reseau.donnees.stations_en_echec || {}).length > 0
              ? ` Vue partielle : ${Object.entries(reseau.donnees.stations_en_echec)
                  .map(([station, cause]) => `${station} (${cause})`)
                  .join(', ')}.`
              : ''}
          </p>
        )}
      </Cadre>

      <div className="grille grille--large-gauche">
        <div>
          <Cadre
            titre="Itinéraires proposés"
            sous_titre={
              resultat
                ? `${resultat.nb_itineraires} proposition(s) — ${resultat.nb_directs} directe(s), ` +
                  `${resultat.nb_composes} avec correspondance, ${resultat.reservables} réservable(s) ` +
                  `intégralement. Recherche exécutée en ${resultat.recherche.duree_ms} ms.`
                : 'Lancez une recherche : la plateforme interrogera les stations en direct.'
            }
          >
            <Erreur erreur={erreurRecherche} />
            <Erreur erreur={erreurReservation} />
            {resultat && (
              <>
                <Info ton={resultat.diagnostic.satisfaite ? 'info' : 'attention'}>
                  {resultat.diagnostic.message}
                  {resultat.diagnostic.pistes?.length > 0 && (
                    <ul style={{ margin: '0.3rem 0 0', paddingLeft: '1.1rem' }}>
                      {resultat.diagnostic.pistes.map((piste, index) => (
                        <li key={index}>{piste}</li>
                      ))}
                    </ul>
                  )}
                </Info>
                <p className="fraicheur">
                  Corrélation <span className="mono">{resultat.recherche.correlation_id}</span> —
                  réutilisable dans le tableau de bord technique pour revoir les appels SOAP et
                  REST que cette recherche a provoqués.
                </p>
                {resultat.itineraires.map((itineraire) => (
                  <Itineraire
                    key={itineraire.id}
                    itineraire={itineraire}
                    retenu={retenu?.id === itineraire.id}
                    surChoix={setRetenu}
                    surReservation={reserver}
                    enCours={reservationEnCours}
                    connecte={Boolean(session)}
                  />
                ))}
                {/* Déclarer une intention a du sens même quand une offre
                    existe : le voyageur annonce un déplacement futur, que
                    l'agent verra dans la demande de son créneau. */}
                <div className="ligne-champs" style={{ marginTop: '0.8rem' }}>
                  <Champ libelle="Jour envisagé" aide="Facultatif">
                    <input
                      type="date"
                      value={formulaire.date_souhaitee}
                      onChange={modifier('date_souhaitee')}
                    />
                  </Champ>
                  <Champ libelle="Créneau envisagé" aide="Heure de début">
                    <select
                      value={formulaire.creneau_souhaite}
                      onChange={modifier('creneau_souhaite')}
                    >
                      <option value="">— indifférent —</option>
                      {Array.from({ length: 24 }, (_, heure) => (
                        <option key={heure} value={heure}>
                          {String(heure).padStart(2, '0')} h
                        </option>
                      ))}
                    </select>
                  </Champ>
                  <Bouton variante="discret" onClick={declarerIntention}>
                    {resultat.nb_itineraires === 0
                      ? 'Signaler que ce trajet m’intéresse'
                      : 'Déclarer une intention de déplacement'}
                  </Bouton>
                </div>
                {messageIntention && <Info>{messageIntention}</Info>}
              </>
            )}
          </Cadre>

          {workflow && <Workflow workflow={workflow} />}

          <MesVoyages
            session={session}
            workflowCourant={null}
            surWorkflow={setWorkflow}
            rafraichissement={rafraichissement}
          />
        </div>

        <div>
          <Notifications session={session} rafraichissement={rafraichissement} />
          {resultat?.reseau && (
            <Cadre titre="Ce que la recherche a interrogé" discret>
              <div className="indicateurs">
                <Indicateur titre="Villes du réseau" valeur={resultat.reseau.nb_villes} />
                <Indicateur titre="Liaisons publiées" valeur={resultat.reseau.nb_trajets} />
                <Indicateur
                  titre="Correspondances max."
                  valeur={resultat.reseau.correspondances_max}
                  precision="Règle de configuration, pas une limite technique."
                />
              </div>
              <hr className="separateur" />
              <div className="paire">
                <span className="paire__cle">Stations interrogées</span>
                <span className="paire__valeur">
                  {(resultat.reseau.stations_interrogees || []).join(', ')}
                </span>
              </div>
              <div className="paire">
                <span className="paire__cle">Stations en échec</span>
                <span className="paire__valeur">
                  {Object.keys(resultat.reseau.stations_en_echec || {}).length === 0
                    ? 'aucune'
                    : Object.keys(resultat.reseau.stations_en_echec).join(', ')}
                </span>
              </div>
            </Cadre>
          )}
        </div>
      </div>
    </>
  )
}
