// Espace agent d'une station — un même composant pour Gafsa et Sfax.
//
// Point essentiel : l'exploitation de la station passe UNIQUEMENT par sa
// station. Tout ce qui fait tourner le guichet — louages, passagers,
// réservations, départs — continue de fonctionner quand la plateforme est
// arrêtée, ce qui est la définition même de l'autonomie d'un service.
//
// Une seule exception, isolée et signalée comme telle : le panneau « demande
// observée ». Les intentions de déplacement sont déclarées par des voyageurs
// auprès de LouageConnect ; la station ne peut pas les connaître seule. Ce
// panneau est donc le seul à interroger la plateforme, et son indisponibilité
// n'empêche rien d'autre.
//
// Les deux stations exposent des contrats différents (SOAP pour Gafsa, REST
// pour Sfax) mais la même façade JSON d'exploitation : un seul composant
// suffit, la seule différence absorbée étant le préfixe de chemin.

import { useCallback, useMemo, useState } from 'react'
import { ADRESSE_PLATEFORME, appelerStation, plateforme } from '../api/services.js'
import { useRessource, useSession } from '../hooks.js'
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
  horodatage,
  minutes,
} from '../composants.jsx'

/* --------------------------------------------------------------- connexion */
function ConnexionAgent({ station, surConnexion, avertissement = null }) {
  const [identifiant, setIdentifiant] = useState(station.agentDemo)
  const [motDePasse, setMotDePasse] = useState('')
  const [erreur, setErreur] = useState(null)
  const [enCours, setEnCours] = useState(false)

  const sante = useRessource(() => appelerStation(station, '/sante'), [station.id])

  const envoyer = async (evenement) => {
    evenement.preventDefault()
    setErreur(null)
    setEnCours(true)
    try {
      const reponse = await appelerStation(station, '/auth/token', {
        methode: 'POST',
        corps: { identifiant, mot_de_passe: motDePasse },
      })
      surConnexion(reponse)
    } catch (exception) {
      setErreur(exception)
    } finally {
      setEnCours(false)
    }
  }

  return (
    <div className="grille grille--2">
      <Cadre
        titre={`Espace agent — ${station.nom}`}
        sous_titre={`Authentification auprès de la station elle-même (${station.base}). Cet espace ne passe jamais par la plateforme.`}
      >
        {avertissement ? <Info>{avertissement}</Info> : null}
        <Erreur erreur={erreur} />
        <form onSubmit={envoyer}>
          <Champ libelle="Identifiant agent">
            <input value={identifiant} onChange={(e) => setIdentifiant(e.target.value)} required />
          </Champ>
          <Champ libelle="Mot de passe">
            <input
              type="password"
              value={motDePasse}
              onChange={(e) => setMotDePasse(e.target.value)}
              required
              autoComplete="current-password"
            />
          </Champ>
          <button type="submit" className="bouton" disabled={enCours}>
            {enCours ? 'Appel de la station…' : 'Se connecter'}
          </button>
        </form>
      </Cadre>

      <Cadre titre="État de la station" discret>
        <EtatChargement ressource={sante} libelle="Santé" />
        {sante.donnees && (
          <>
            <div className="indicateurs">
              <Indicateur titre="Statut" valeur={sante.donnees.statut} />
              <Indicateur titre="Louages actifs" valeur={sante.donnees.louages_actifs} />
              <Indicateur
                titre="Événements en attente"
                valeur={sante.donnees.evenements_en_attente}
                precision="Non encore transmis à la plateforme."
              />
            </div>
            <hr className="separateur" />
            <div className="paire">
              <span className="paire__cle">Protocole publié</span>
              <span className="paire__valeur">
                <Etiquette>{sante.donnees.protocole}</Etiquette>
              </span>
            </div>
            <div className="paire">
              <span className="paire__cle">Version du contrat</span>
              <span className="paire__valeur">{sante.donnees.version_contrat}</span>
            </div>
            <div className="paire">
              <span className="paire__cle">Horloge de la station</span>
              <span className="paire__valeur">
                {sante.donnees.horloge?.mode} ×{sante.donnees.horloge?.vitesse}
              </span>
            </div>
            <div className="paire">
              <span className="paire__cle">Base de données</span>
              <span className="paire__valeur mono">{sante.donnees.base_de_donnees}</span>
            </div>
          </>
        )}
        <Info>
          Chaque station détient sa propre base. La plateforme n’y accède jamais : elle ne
          dispose que des opérations publiées dans le contrat.
        </Info>
      </Cadre>
    </div>
  )
}

/* ------------------------------------------------------------------ louages */
function ActionsLouage({ station, jeton, cleAdmin, louage, surAction }) {
  const [nom, setNom] = useState('')
  const [places, setPlaces] = useState(1)
  const [ouvert, setOuvert] = useState(false)

  const executer = async (promesse, libelle) => {
    try {
      const resultat = await promesse
      surAction({ ton: 'succes', message: `${libelle} : opération acceptée par la station.`, resultat })
    } catch (exception) {
      surAction({ ton: 'erreur', message: `${libelle} — ${exception.message}`, resultat: null })
    }
  }

  const options = { jeton, cleApi: cleAdmin || undefined }

  return (
    <div>
      <div className="rangee">
        <Bouton variante="petit" onClick={() => setOuvert(!ouvert)}>
          {ouvert ? 'Fermer' : 'Agir'}
        </Bouton>
        <Bouton
          variante="petit"
          onClick={() =>
            executer(
              appelerStation(station, `/louages/${louage.id}/depart`, {
                methode: 'POST',
                corps: { force: false, motif: null },
                ...options,
              }),
              'Départ',
            )
          }
        >
          Départ
        </Bouton>
        <Bouton
          variante="petit"
          onClick={() =>
            executer(
              appelerStation(station, `/louages/${louage.id}/arrivee`, {
                methode: 'POST',
                corps: { motif: null },
                ...options,
              }),
              'Arrivée',
            )
          }
        >
          Arrivée
        </Bouton>
      </div>
      {ouvert && (
        <div style={{ marginTop: '0.4rem' }}>
          <div className="ligne-champs">
            <Champ libelle="Passager présent">
              <input value={nom} onChange={(e) => setNom(e.target.value)} placeholder="Nom complet" />
            </Champ>
            <Champ libelle="Places">
              <input
                type="number"
                min={1}
                max={4}
                value={places}
                onChange={(e) => setPlaces(Number(e.target.value))}
              />
            </Champ>
            <Bouton
              variante="petit"
              disabled={nom.trim().length < 2}
              onClick={() =>
                executer(
                  appelerStation(station, `/louages/${louage.id}/passagers`, {
                    methode: 'POST',
                    corps: { nom: nom.trim(), nb_places: places },
                    ...options,
                  }).then((r) => {
                    setNom('')
                    return r
                  }),
                  'Enregistrement du passager',
                )
              }
            >
              Enregistrer au guichet
            </Bouton>
          </div>
          <div className="rangee" style={{ marginTop: '0.3rem' }}>
            <Bouton
              variante="petit"
              onClick={() =>
                executer(
                  appelerStation(station, `/louages/${louage.id}/depart`, {
                    methode: 'POST',
                    corps: { force: true, motif: 'départ forcé par l’agent' },
                    ...options,
                  }),
                  'Départ forcé',
                )
              }
              title="Autorisé seulement au-delà du taux d'occupation minimal fixé par la station."
              aria-label="Forcer le départ du louage"
            >
              Forcer le départ
            </Bouton>
            <Bouton
              variante="petit"
              onClick={() =>
                executer(
                  appelerStation(station, `/louages/${louage.id}/indisponible`, {
                    methode: 'POST',
                    parametres: { motif: 'panne constatée au guichet' },
                    ...options,
                  }),
                  'Mise en indisponibilité',
                )
              }
            >
              Déclarer indisponible
            </Bouton>
          </div>
        </div>
      )}
    </div>
  )
}

function Louages({ station, jeton, cleAdmin }) {
  const [action, setAction] = useState(null)
  const [filtre, setFiltre] = useState('')
  const louages = useRessource(
    () =>
      appelerStation(station, '/louages', {
        jeton,
        parametres: { actifs_seulement: true, destination: filtre || undefined },
      }),
    [station.id, jeton, filtre],
  )

  const recharger = () => louages.recharger().catch(() => {})

  const surAction = (resultat) => {
    setAction(resultat)
    recharger()
  }

  return (
    <Cadre
      titre="Louages en station"
      sous_titre="File d'attente réelle de la station : un louage part quand il est plein, ou quand l'agent force le départ dans les règles."
      outils={
        <>
          <input
            placeholder="filtrer par destination"
            value={filtre}
            onChange={(e) => setFiltre(e.target.value)}
          />
          <Bouton variante="petit" onClick={recharger}>
            Actualiser
          </Bouton>
        </>
      }
    >
      <EtatChargement ressource={louages} libelle="Louages" />
      {action && <Info ton={action.ton}>{action.message}</Info>}
      <Tableau
        colonnes={[
          { cle: 'id', titre: 'Identifiant', classe: 'mono-cell' },
          {
            cle: 'destination',
            titre: 'Destination',
            rendu: (l) => (
              <>
                <b>{l.destination}</b>
                <div className="segment__detail">
                  depuis {l.ville_depart} · {minutes(l.duree_minutes)} · {dinars(l.tarif_dt)}
                </div>
              </>
            ),
          },
          {
            cle: 'vehicule',
            titre: 'Véhicule',
            rendu: (l) => (
              <>
                <div className="mono">{l.immatriculation}</div>
                <div className="segment__detail">
                  {l.modele}
                  {l.chauffeur_nom ? ` · ${l.chauffeur_nom}` : ''}
                </div>
              </>
            ),
          },
          { cle: 'position_file', titre: 'File', classe: 'num' },
          { cle: 'etat', titre: 'État', rendu: (l) => <Etiquette>{l.etat}</Etiquette> },
          {
            cle: 'places',
            titre: 'Places',
            rendu: (l) => {
              const d = l.disponibilite || {}
              return (
                <>
                  <div>
                    {d.places_occupees ?? 0} présent(s) · {d.places_reservees ?? 0} confirmée(s) ·{' '}
                    {d.places_bloquees ?? 0} bloquée(s)
                  </div>
                  <div className="segment__detail">
                    {d.places_libres ?? 0} libre(s) sur {d.places_capacite ?? 0} · quota en ligne
                    restant {d.quota_en_ligne_restant ?? 0}
                  </div>
                </>
              )
            },
          },
          {
            cle: 'actions',
            titre: 'Exploitation',
            rendu: (l) => (
              <ActionsLouage
                station={station}
                jeton={jeton}
                cleAdmin={cleAdmin}
                louage={l}
                surAction={surAction}
              />
            ),
          },
        ]}
        lignes={louages.donnees || []}
        cleLigne={(l) => l.id}
        vide="Aucun louage actif en station."
      />
      {action?.resultat && <Brut titre="Réponse de la dernière opération" valeur={action.resultat} />}
    </Cadre>
  )
}

/* ------------------------------------------------------------ réservations */
function Reservations({ station, jeton }) {
  const [etat, setEtat] = useState('')
  const [message, setMessage] = useState(null)
  const reservations = useRessource(
    () =>
      appelerStation(station, '/reservations', {
        jeton,
        parametres: { etat: etat || undefined, limite: 50 },
      }),
    [station.id, jeton, etat],
  )

  const checkIn = async (code) => {
    try {
      const resultat = await appelerStation(station, `/reservations/${code}/check-in`, {
        methode: 'POST',
        jeton,
      })
      setMessage({ ton: 'succes', texte: `Présence enregistrée : ${code} est ${resultat.etat}.` })
    } catch (exception) {
      setMessage({ ton: 'erreur', texte: exception.message })
    }
    reservations.recharger().catch(() => {})
  }

  return (
    <Cadre
      titre="Réservations détenues par la station"
      sous_titre="Les places réservées en ligne par la plateforme apparaissent ici : c'est la station qui les détient, pas la plateforme."
      outils={
        <>
          <select value={etat} onChange={(e) => setEtat(e.target.value)}>
            <option value="">tous les états</option>
            {['TEMPORAIRE', 'CONFIRMEE', 'CHECK_IN_EFFECTUE', 'UTILISEE', 'ANNULEE', 'EXPIREE'].map(
              (valeur) => (
                <option key={valeur} value={valeur}>
                  {valeur}
                </option>
              ),
            )}
          </select>
          <Bouton variante="petit" onClick={() => reservations.recharger().catch(() => {})}>
            Actualiser
          </Bouton>
        </>
      }
    >
      <EtatChargement ressource={reservations} libelle="Réservations" />
      {message && <Info ton={message.ton}>{message.texte}</Info>}
      <Tableau
        colonnes={[
          { cle: 'code', titre: 'Code', classe: 'mono-cell' },
          { cle: 'nom_passager', titre: 'Passager' },
          {
            cle: 'trajet',
            titre: 'Trajet',
            rendu: (r) => `${r.ville_depart} → ${r.destination}`,
          },
          { cle: 'nb_places', titre: 'Places', classe: 'num' },
          { cle: 'etat', titre: 'État', rendu: (r) => <Etiquette>{r.etat}</Etiquette> },
          { cle: 'louage_id', titre: 'Louage', classe: 'mono-cell' },
          {
            cle: 'expire_le',
            titre: 'Expire le',
            rendu: (r) => (r.expire_le ? horodatage(r.expire_le) : '—'),
          },
          {
            cle: 'actions',
            titre: '',
            rendu: (r) =>
              ['TEMPORAIRE', 'CONFIRMEE'].includes(r.etat) ? (
                <Bouton variante="petit" onClick={() => checkIn(r.code)}>
                  Check-in
                </Bouton>
              ) : null,
          },
        ]}
        lignes={reservations.donnees || []}
        cleLigne={(r) => r.code}
        vide="Aucune réservation enregistrée."
      />
    </Cadre>
  )
}

/* -------------------------------------------------------------- référentiel */
function Referentiel({ station, jeton }) {
  const [message, setMessage] = useState(null)
  const [nouveauLouage, setNouveauLouage] = useState({ vehicule_id: '', destination_id: '' })

  const vehicules = useRessource(
    () => appelerStation(station, '/vehicules', { jeton }),
    [station.id, jeton],
  )
  const destinations = useRessource(
    () => appelerStation(station, '/destinations', { jeton }),
    [station.id, jeton],
  )
  const chauffeurs = useRessource(
    () => appelerStation(station, '/chauffeurs', { jeton }),
    [station.id, jeton],
  )

  const creerLouage = async () => {
    setMessage(null)
    try {
      const resultat = await appelerStation(station, '/louages', {
        methode: 'POST',
        jeton,
        parametres: {
          vehicule_id: nouveauLouage.vehicule_id,
          destination_id: nouveauLouage.destination_id,
        },
      })
      setMessage({
        ton: 'succes',
        texte: `Louage ${resultat.id} placé en file pour ${resultat.destination} (position ${resultat.position_file}).`,
      })
    } catch (exception) {
      setMessage({ ton: 'erreur', texte: exception.message })
    }
  }

  return (
    <Cadre
      titre="Référentiel et mise en file"
      sous_titre="Chauffeurs, véhicules et destinations appartiennent à la station. Placer un véhicule en file crée un louage."
      outils={
        <Bouton
          variante="petit"
          onClick={() => {
            vehicules.recharger().catch(() => {})
            destinations.recharger().catch(() => {})
            chauffeurs.recharger().catch(() => {})
          }}
        >
          Actualiser
        </Bouton>
      }
    >
      {message && <Info ton={message.ton}>{message.texte}</Info>}
      <Erreur erreur={vehicules.erreur || destinations.erreur || chauffeurs.erreur} />

      <div className="ligne-champs">
        <Champ libelle="Véhicule">
          <select
            value={nouveauLouage.vehicule_id}
            onChange={(e) => setNouveauLouage((a) => ({ ...a, vehicule_id: e.target.value }))}
          >
            <option value="">— choisir —</option>
            {(vehicules.donnees || [])
              .filter((v) => v.actif)
              .map((v) => (
                <option key={v.id} value={v.id}>
                  {v.immatriculation} — {v.modele} ({v.capacite} places)
                </option>
              ))}
          </select>
        </Champ>
        <Champ libelle="Destination">
          <select
            value={nouveauLouage.destination_id}
            onChange={(e) => setNouveauLouage((a) => ({ ...a, destination_id: e.target.value }))}
          >
            <option value="">— choisir —</option>
            {(destinations.donnees || [])
              .filter((d) => d.actif)
              .map((d) => (
                <option key={d.id} value={d.id}>
                  {d.ville} — {dinars(d.tarif_dt)}
                </option>
              ))}
          </select>
        </Champ>
        <Bouton
          onClick={creerLouage}
          disabled={!nouveauLouage.vehicule_id || !nouveauLouage.destination_id}
        >
          Placer en file d’attente
        </Bouton>
      </div>

      <hr className="separateur" />
      <div className="grille grille--3">
        <div>
          <h3>Chauffeurs</h3>
          <ul className="liste-propre">
            {(chauffeurs.donnees || []).map((c) => (
              <li key={c.id}>
                {c.nom_complet}
                <div className="segment__detail">
                  permis {c.numero_permis} · {c.telephone || 'sans téléphone'}{' '}
                  {c.actif ? '' : '· inactif'}
                </div>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h3>Véhicules</h3>
          <ul className="liste-propre">
            {(vehicules.donnees || []).map((v) => (
              <li key={v.id}>
                <span className="mono">{v.immatriculation}</span> — {v.modele}
                <div className="segment__detail">
                  {v.capacite} places {v.actif ? '' : '· inactif'}
                </div>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h3>Destinations desservies</h3>
          <ul className="liste-propre">
            {(destinations.donnees || []).map((d) => (
              <li key={d.id}>
                {d.ville} — {dinars(d.tarif_dt)}
                <div className="segment__detail">
                  {d.distance_km} km · {minutes(d.duree_minutes)} {d.actif ? '' : '· inactive'}
                </div>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </Cadre>
  )
}

/* ------------------------------------------------- départs et statistiques */
function Statistiques({ station, jeton }) {
  const departs = useRessource(
    // « /departs » donne l'ordre de la file en cours ; l'historique des départs
    // déjà effectués, avec véhicule, remplissage et occupation, est sur
    // « /historique » — c'est lui que ce tableau présente.
    () => appelerStation(station, '/historique', { jeton, parametres: { limite: 25 } }),
    [station.id, jeton],
  )
  const frequentation = useRessource(
    () => appelerStation(station, '/statistiques/frequentation', { jeton }),
    [station.id, jeton],
  )
  const tauxArrivee = useRessource(
    () => appelerStation(station, '/statistiques/taux-arrivee', { jeton }),
    [station.id, jeton],
  )

  const listeDeparts = Array.isArray(departs.donnees)
    ? departs.donnees
    : departs.donnees?.departs || departs.donnees?.historique || []

  return (
    <Cadre
      titre="Départs observés et statistiques de la station"
      sous_titre="Comptages et moyennes calculés par la station sur ses propres observations. Aucun modèle prédictif, aucune extrapolation."
    >
      <Erreur erreur={frequentation.erreur || departs.erreur} />
      {frequentation.donnees?.total && (
        <div className="indicateurs">
          <Indicateur titre="Départs observés" valeur={frequentation.donnees.total.departs} />
          <Indicateur
            titre="Voyageurs transportés"
            valeur={frequentation.donnees.total.voyageurs}
          />
          <Indicateur
            titre="Taux d’occupation moyen"
            valeur={
              frequentation.donnees.total.taux_occupation_moyen === null ||
              frequentation.donnees.total.taux_occupation_moyen === undefined
                ? null
                : `${Math.round(frequentation.donnees.total.taux_occupation_moyen * 100)} %`
            }
          />
          <Indicateur
            titre="Remplissage moyen"
            valeur={frequentation.donnees.total.duree_remplissage_moyenne_minutes}
            unite="min"
            precision="Durée moyenne entre la mise en file et le départ."
          />
        </div>
      )}

      {frequentation.donnees?.reservations_par_etat &&
        Object.keys(frequentation.donnees.reservations_par_etat).length > 0 && (
          <p className="segment__detail">
            Réservations enregistrées par la station :{' '}
            {Object.entries(frequentation.donnees.reservations_par_etat)
              .map(([etat, nombre]) => `${etat} : ${nombre}`)
              .join(' · ')}
          </p>
        )}

      {tauxArrivee.donnees?.length > 0 && (
        <>
          <hr className="separateur" />
          <h3>Taux d’arrivée mesurés par destination</h3>
          <Tableau
            colonnes={[
              { cle: 'destination', titre: 'Destination' },
              {
                cle: 'taux_par_heure',
                titre: 'Voyageurs / heure',
                classe: 'num',
                rendu: (t) => (t.observations ? t.taux_par_heure : 'non mesurable'),
              },
              {
                cle: 'ecart_type_par_heure',
                titre: 'Écart-type',
                classe: 'num',
                rendu: (t) => (t.observations ? t.ecart_type_par_heure : '—'),
              },
              { cle: 'observations', titre: 'Observations', classe: 'num' },
              {
                cle: 'creneau',
                titre: 'Créneau',
                classe: 'num',
                rendu: (t) =>
                  t.creneau === null || t.creneau === undefined ? 'tous' : `${t.creneau} h`,
              },
              { cle: 'methode', titre: 'Méthode' },
            ]}
            lignes={tauxArrivee.donnees}
            cleLigne={(t) => t.destination}
          />
        </>
      )}

      <hr className="separateur" />
      <h3>Derniers départs</h3>
      <Tableau
        colonnes={[
          { cle: 'destination', titre: 'Destination' },
          { cle: 'immatriculation', titre: 'Véhicule', classe: 'mono-cell' },
          { cle: 'depart_le', titre: 'Départ', rendu: (d) => horodatage(d.depart_le) },
          {
            cle: 'duree_remplissage_minutes',
            titre: 'Remplissage',
            classe: 'num',
            rendu: (d) => minutes(d.duree_remplissage_minutes),
          },
          {
            cle: 'occupation',
            titre: 'Occupation',
            classe: 'num',
            rendu: (d) => `${d.nb_passagers}/${d.capacite}`,
          },
          {
            cle: 'arrivee_le',
            titre: 'Arrivée',
            rendu: (d) => (d.arrivee_le ? horodatage(d.arrivee_le) : 'en trajet'),
          },
        ]}
        lignes={listeDeparts}
        cleLigne={(d, i) => d.id ?? i}
        vide="Aucun départ enregistré."
      />
    </Cadre>
  )
}

/* -------------------------------------------------------- outbox webhooks */
function Evenements({ station, jeton, cleAdmin }) {
  const evenements = useRessource(
    () => appelerStation(station, '/evenements', { jeton, parametres: { limite: 30 } }),
    [station.id, jeton],
    { intervalle: 8000 },
  )
  const [message, setMessage] = useState(null)

  const rejouerEpuises = async () => {
    setMessage(null)
    try {
      const resultat = await appelerStation(station, '/admin/evenements/rejouer-epuises', {
        methode: 'POST',
        jeton,
        cleApi: cleAdmin || undefined,
      })
      setMessage({
        ton: 'succes',
        texte: `${resultat.remis_en_file} événement(s) remis en file ; ${resultat.en_attente} en attente de transmission.`,
      })
      evenements.recharger().catch(() => {})
    } catch (exception) {
      setMessage({ ton: 'erreur', texte: exception.message })
    }
  }

  const balayer = async () => {
    setMessage(null)
    try {
      const resultat = await appelerStation(station, '/admin/expirations', {
        methode: 'POST',
        jeton,
        cleApi: cleAdmin || undefined,
      })
      setMessage({
        ton: 'succes',
        texte: `${resultat.nombre} réservation(s) expirée(s) par la station : ${
          resultat.expirees?.join(', ') || 'aucune'
        }.`,
      })
    } catch (exception) {
      setMessage({ ton: 'erreur', texte: exception.message })
    }
  }

  return (
    <Cadre
      titre="File d’événements sortants"
      sous_titre="La station écrit ses événements dans la même transaction que le fait métier, puis les transmet à la plateforme. Si la plateforme est arrêtée, ils s'accumulent ici — la station continue de fonctionner."
      outils={
        <>
          <Bouton variante="petit" onClick={balayer}>
            Balayer les expirations
          </Bouton>
          <Bouton
            variante="petit"
            onClick={rejouerEpuises}
            title="Les tentatives de livraison sont bornées : ce bouton relance celles qui les ont épuisées."
            aria-label="Rejouer les événements épuisés"
          >
            Rejouer les livraisons épuisées
          </Bouton>
          <Bouton variante="petit" onClick={() => evenements.recharger().catch(() => {})}>
            Actualiser
          </Bouton>
        </>
      }
    >
      <EtatChargement ressource={evenements} libelle="Événements" />
      {message && <Info ton={message.ton}>{message.texte}</Info>}
      {evenements.donnees && (
        <div className="indicateurs" style={{ marginBottom: '0.7rem' }}>
          <Indicateur
            titre="En attente de transmission"
            valeur={evenements.donnees.en_attente}
            precision="Nombre d’événements non encore livrés à la plateforme."
          />
          <Indicateur titre="Station émettrice" valeur={evenements.donnees.station_id} />
        </div>
      )}
      <Tableau
        colonnes={[
          { cle: 'type', titre: 'Type' },
          { cle: 'event_id', titre: 'Identifiant', classe: 'mono-cell' },
          {
            cle: 'horodatage',
            titre: 'Émis le',
            rendu: (e) => horodatage(e.horodatage || e.cree_le),
          },
          {
            cle: 'correlation_id',
            titre: 'Corrélation',
            classe: 'mono-cell',
            rendu: (e) => e.correlation_id || '—',
          },
          {
            cle: 'donnees',
            titre: 'Données',
            rendu: (e) => <Brut titre="charge" valeur={e.donnees} />,
          },
        ]}
        lignes={evenements.donnees?.derniers || []}
        cleLigne={(e) => e.event_id}
        vide="Aucun événement publié pour le moment."
      />
    </Cadre>
  )
}

/* --------------------------------------------------------------- demande */
/**
 * Demande observée par LouageConnect pour cette ville de départ.
 *
 * La capacité utilisée pour en déduire un nombre de véhicules n'est pas
 * choisie par la plateforme : c'est la capacité médiane des véhicules de
 * CETTE station, lue chez elle. La plateforme ne fait que la division.
 */
function DemandeObservee({ station, capaciteMediane }) {
  const planification = useRessource(
    () =>
      capaciteMediane
        ? plateforme.get('/supervision/demande/planification', {
            parametres: {
              capacite_vehicule: capaciteMediane,
              ville_depart: station.ville,
            },
          })
        : Promise.resolve(null),
    [station.ville, capaciteMediane],
    { auto: Boolean(capaciteMediane) },
  )

  const donnees = planification.donnees

  return (
    <Cadre
      titre="Demande observée (source : LouageConnect)"
      sous_titre={`Intentions déclarées par des voyageurs auprès de la plateforme (${ADRESSE_PLATEFORME}). Seul panneau de cet écran à sortir de la station : son absence n'empêche aucune opération.`}
      outils={
        <Bouton variante="petit" onClick={() => planification.recharger().catch(() => {})}>
          Actualiser
        </Bouton>
      }
    >
      {planification.erreur ? (
        <Info ton="attention">
          Plateforme injoignable : {planification.erreur.message} La station continue de
          fonctionner normalement ; seules les intentions de déplacement sont indisponibles.
        </Info>
      ) : null}
      {!capaciteMediane ? (
        <p className="vide">
          Capacité des véhicules inconnue pour l’instant : le besoin en véhicules ne peut pas
          être déduit.
        </p>
      ) : null}
      {donnees ? (
        <>
          <div className="indicateurs">
            <Indicateur titre="Capacité retenue" valeur={`${donnees.capacite_vehicule_utilisee} pl.`} />
            <Indicateur titre="Créneaux demandés" valeur={donnees.creneaux.length} />
            <Indicateur titre="Intentions sans date" valeur={donnees.intentions_sans_date} />
          </div>
          <Tableau
            colonnes={[
              { cle: 'date_souhaitee', titre: 'Jour' },
              {
                cle: 'creneau_souhaite',
                titre: 'Créneau',
                rendu: (l) =>
                  l.creneau_souhaite === null
                    ? '—'
                    : `${String(l.creneau_souhaite).padStart(2, '0')} h`,
              },
              {
                cle: 'liaison',
                titre: 'Liaison',
                rendu: (l) => `${l.ville_depart} → ${l.ville_arrivee}`,
              },
              { cle: 'voyageurs_interesses', titre: 'Voyageurs', classe: 'num' },
              { cle: 'places_demandees', titre: 'Places', classe: 'num' },
              {
                cle: 'vehicules_suggeres',
                titre: 'Véhicules suggérés',
                classe: 'num',
                rendu: (l) => <Etiquette ton="attention">{l.vehicules_suggeres}</Etiquette>,
              },
            ]}
            lignes={donnees.creneaux}
            cleLigne={(l) =>
              `${l.date_souhaitee}-${l.creneau_souhaite}-${l.ville_depart}-${l.ville_arrivee}`
            }
            vide="Aucune intention datée pour cette ville de départ."
          />
          <p className="segment__detail">{donnees.methode}</p>
          <Info>{donnees.avertissement}</Info>
        </>
      ) : null}
    </Cadre>
  )
}

/* ------------------------------------------------------------------ espace */
export default function EspaceAgent({ station }) {
  // Chaque station juge elle-même le jeton que le navigateur a conservé :
  // l'espace agent ne passe jamais par la plateforme, y compris pour cela.
  const [session, ouvrirSession, fermerSession, etatSession] = useSession(
    `louageconnect.agent.${station.id}`,
    {
      verifier: (enregistree) =>
        appelerStation(station, '/auth/moi', { jeton: enregistree.access_token }),
    },
  )
  const [cleAdmin, setCleAdmin] = useState('')

  const tableauBord = useRessource(
    () =>
      session
        ? appelerStation(
            station,
            station.id === 'gafsa' ? '/tableau-bord' : '/statistiques/tableau-bord',
            { jeton: session.access_token },
          )
        : Promise.resolve(null),
    [station.id, session?.access_token],
    { auto: Boolean(session), intervalle: session ? 10000 : 0 },
  )

  const contrat = useRessource(() => appelerStation(station, '/contrat'), [station.id])

  // Capacité médiane des véhicules de cette station, lue chez elle. Elle
  // sert au panneau « demande observée » : la plateforme ne connaît pas le
  // parc d'une station et ne doit pas en supposer la taille.
  const parc = useRessource(
    () =>
      session
        ? appelerStation(station, '/vehicules', { jeton: session.access_token })
        : Promise.resolve(null),
    [station.id, session?.access_token],
    { auto: Boolean(session) },
  )
  const capaciteMediane = useMemo(() => {
    const capacites = (parc.donnees || [])
      .filter((v) => v.actif !== false && v.capacite > 0)
      .map((v) => v.capacite)
      .sort((a, b) => a - b)
    if (capacites.length === 0) return null
    return capacites[Math.floor(capacites.length / 2)]
  }, [parc.donnees])

  const deconnecter = useCallback(() => {
    fermerSession()
  }, [fermerSession])

  if (!session) {
    return (
      <ConnexionAgent
        station={station}
        surConnexion={ouvrirSession}
        avertissement={etatSession.motifFermeture}
      />
    )
  }

  const bord = tableauBord.donnees
  const regles = bord?.regles_metier

  return (
    <>
      <Cadre
        titre={`${station.nom} — ${session.nom_complet || session.identifiant || 'agent'}`}
        sous_titre={`Toute l'exploitation de cet écran s'adresse directement à ${station.base} : la station reste utilisable quand la plateforme est arrêtée. Seul le panneau « demande observée », en bas, interroge LouageConnect.`}
        outils={
          <>
            <Champ libelle="Clé d’administration (facultative)">
              <input
                type="password"
                value={cleAdmin}
                onChange={(e) => setCleAdmin(e.target.value)}
                placeholder="pour les opérations d’administration"
                size={22}
              />
            </Champ>
            <Bouton variante="discret" onClick={deconnecter}>
              Se déconnecter
            </Bouton>
          </>
        }
      >
        <EtatChargement ressource={tableauBord} libelle="Tableau de bord" />
        {bord && (
          <>
            <div className="indicateurs">
              <Indicateur titre="Louages actifs" valeur={bord.louages_actifs} />
              <Indicateur titre="Places libres" valeur={bord.places_libres_total} />
              <Indicateur titre="Passagers présents" valeur={bord.passagers_presents_total} />
              <Indicateur titre="Réservations en cours" valeur={bord.reservations_en_cours} />
              <Indicateur titre="Départs du jour" valeur={bord.departs_du_jour} />
            </div>
            <div className="rangee" style={{ marginTop: '0.6rem' }}>
              {Object.entries(bord.louages_par_etat || {}).map(([etat, nombre]) => (
                <Etiquette key={etat}>{`${etat} : ${nombre}`}</Etiquette>
              ))}
            </div>
            {regles && (
              <>
                <hr className="separateur" />
                <h3>Règles métier de la station</h3>
                <div className="grille grille--3">
                  <div className="paire">
                    <span className="paire__cle">Seuil « presque complet »</span>
                    <span className="paire__valeur">{regles.seuil_presque_complet} place(s)</span>
                  </div>
                  <div className="paire">
                    <span className="paire__cle">Blocage d’une place en ligne</span>
                    <span className="paire__valeur">{regles.duree_blocage_secondes} s</span>
                  </div>
                  <div className="paire">
                    <span className="paire__cle">Délai de présentation</span>
                    <span className="paire__valeur">{regles.delai_presentation_secondes} s</span>
                  </div>
                  <div className="paire">
                    <span className="paire__cle">Quota de réservation en ligne</span>
                    <span className="paire__valeur">{regles.quota_reservation_en_ligne}</span>
                  </div>
                  <div className="paire">
                    <span className="paire__cle">Occupation minimale pour forcer un départ</span>
                    <span className="paire__valeur">
                      {Math.round(regles.occupation_min_depart_force * 100)} %
                    </span>
                  </div>
                </div>
              </>
            )}
          </>
        )}
        {contrat.donnees && (
          <>
            <hr className="separateur" />
            <div className="rangee">
              <Etiquette>{contrat.donnees.protocole}</Etiquette>
              <span>Contrat version {contrat.donnees.version_contrat} —</span>
              <a href={`${station.base}${station.contrat}`} target="_blank" rel="noreferrer">
                {station.protocole === 'SOAP' ? 'WSDL publié' : 'description OpenAPI'}
              </a>
              {station.schema && (
                <a href={`${station.base}${station.schema}`} target="_blank" rel="noreferrer">
                  schéma XSD
                </a>
              )}
              {station.documentation && (
                <a href={`${station.base}${station.documentation}`} target="_blank" rel="noreferrer">
                  documentation interactive
                </a>
              )}
            </div>
          </>
        )}
      </Cadre>

      <Louages station={station} jeton={session.access_token} cleAdmin={cleAdmin} />
      <div className="grille grille--2">
        <Reservations station={station} jeton={session.access_token} />
        <Evenements station={station} jeton={session.access_token} cleAdmin={cleAdmin} />
      </div>
      <Referentiel station={station} jeton={session.access_token} />
      <Statistiques station={station} jeton={session.access_token} />
      <DemandeObservee station={station} capaciteMediane={capaciteMediane} />
    </>
  )
}
