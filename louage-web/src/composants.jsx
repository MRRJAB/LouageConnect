// Composants d'interface partagés par les quatre espaces.

import { useState } from 'react'

/** Encadré de section, avec outils optionnels dans l'en-tête. */
export function Cadre({ titre, sous_titre, outils, children, discret = false }) {
  return (
    <section className={discret ? 'cadre cadre--discret' : 'cadre'}>
      {(titre || outils) && (
        <header className="cadre__entete">
          <div>
            {titre && <h2>{titre}</h2>}
            {sous_titre && <p className="cadre__sous-titre">{sous_titre}</p>}
          </div>
          {outils && <div className="cadre__outils">{outils}</div>}
        </header>
      )}
      <div className="cadre__corps">{children}</div>
    </section>
  )
}

const TONS = {
  OK: 'ok',
  SUCCES: 'ok',
  RESERVABLE: 'ok',
  CONFIRME: 'ok',
  CONFIRMEE: 'ok',
  CONFORTABLE: 'ok',
  OUVERT: 'ok',
  PRET_A_PARTIR: 'ok',
  ESTIME: 'attention',
  JUSTE: 'attention',
  TEMPORAIRE: 'attention',
  PRESQUE_COMPLET: 'attention',
  DEGRADE: 'attention',
  PARTIELLE: 'attention',
  COUPE: 'attention',
  CONNEXION: 'attention',
  NON_GARANTI: 'risque',
  INFAISABLE: 'risque',
  ECHEC: 'risque',
  ECHOUEE: 'risque',
  ECHEC_PARTIEL: 'risque',
  IMPOSSIBLE: 'risque',
  EXPIREE: 'risque',
  EXPIRE: 'risque',
  ANNULEE: 'neutre',
  ANNULE: 'neutre',
  INDETERMINEE: 'neutre',
  SOAP: 'soap',
  REST: 'rest',
}

/** Étiquette colorée selon l'état ou le protocole qu'elle nomme. */
export function Etiquette({ children, ton, titre }) {
  const choisi = ton || TONS[String(children)] || 'neutre'
  return (
    <span className={`etiquette etiquette--${choisi}`} title={titre}>
      {children}
    </span>
  )
}

/** Message d'erreur d'un service, présenté sans l'édulcorer. */
export function Erreur({ erreur, children }) {
  if (!erreur && !children) return null
  return (
    <div className="message message--erreur" role="alert">
      {children || (
        <>
          <strong>{erreur.code ? `${erreur.code} — ` : ''}</strong>
          {erreur.message}
          {erreur.statut ? <span className="message__statut"> (HTTP {erreur.statut})</span> : null}
          {erreur.details ? (
            <details>
              <summary>Détails renvoyés par le service</summary>
              <pre>{JSON.stringify(erreur.details, null, 2)}</pre>
            </details>
          ) : null}
        </>
      )}
    </div>
  )
}

export function Info({ children, ton = 'info' }) {
  if (!children) return null
  return <div className={`message message--${ton}`}>{children}</div>
}

/** Bandeau d'état d'un chargement : en cours, échec, ou heure de fraîcheur. */
export function EtatChargement({ ressource, libelle = 'Données' }) {
  const { enCours, erreur, chargeeLe } = ressource
  if (erreur) return <Erreur erreur={erreur} />
  return (
    <p className="fraicheur">
      {enCours ? 'Appel du service en cours…' : null}
      {!enCours && chargeeLe
        ? `${libelle} obtenues du service à ${chargeeLe.toLocaleTimeString('fr-FR')}`
        : null}
      {!enCours && !chargeeLe ? 'Aucun appel effectué pour le moment.' : null}
    </p>
  )
}

export function Bouton({ children, variante = 'normal', ...reste }) {
  return (
    <button type="button" className={`bouton bouton--${variante}`} {...reste}>
      {children}
    </button>
  )
}

export function Champ({ libelle, aide, children }) {
  return (
    <label className="champ">
      <span className="champ__libelle">{libelle}</span>
      {children}
      {aide && <span className="champ__aide">{aide}</span>}
    </label>
  )
}

/** Tableau générique : colonnes = [{ cle, titre, rendu? , classe? }]. */
export function Tableau({ colonnes, lignes, cleLigne, vide = 'Aucune donnée.' }) {
  if (!lignes || lignes.length === 0) {
    return <p className="vide">{vide}</p>
  }
  return (
    <div className="tableau__cadre">
      <table className="tableau">
        <thead>
          <tr>
            {colonnes.map((colonne) => (
              <th key={colonne.cle} className={colonne.classe}>
                {colonne.titre}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {lignes.map((ligne, index) => (
            <tr key={cleLigne ? cleLigne(ligne, index) : index}>
              {colonnes.map((colonne) => (
                <td key={colonne.cle} className={colonne.classe}>
                  {colonne.rendu ? colonne.rendu(ligne, index) : ligne[colonne.cle]}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** Indicateur chiffré. La provenance est toujours nommée. */
export function Indicateur({ titre, valeur, unite, precision }) {
  return (
    <div className="indicateur">
      <span className="indicateur__titre">{titre}</span>
      <span className="indicateur__valeur">
        {valeur === null || valeur === undefined ? '—' : valeur}
        {unite && valeur !== null && valeur !== undefined ? <small> {unite}</small> : null}
      </span>
      {precision && <span className="indicateur__precision">{precision}</span>}
    </div>
  )
}

/** Bloc dépliable montrant la charge JSON brute d'un service. */
export function Brut({ titre = 'Réponse brute du service', valeur }) {
  const [ouvert, setOuvert] = useState(false)
  if (valeur === null || valeur === undefined) return null
  return (
    <details className="brut" open={ouvert} onToggle={(e) => setOuvert(e.target.open)}>
      <summary>{titre}</summary>
      <pre>{typeof valeur === 'string' ? valeur : JSON.stringify(valeur, null, 2)}</pre>
    </details>
  )
}

export function horodatage(valeur) {
  if (!valeur) return '—'
  const date = new Date(valeur)
  if (Number.isNaN(date.getTime())) return String(valeur)
  return date.toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'medium' })
}

export function heure(valeur) {
  if (!valeur) return '—'
  const date = new Date(valeur)
  if (Number.isNaN(date.getTime())) return String(valeur)
  return date.toLocaleTimeString('fr-FR')
}

export function minutes(valeur) {
  if (valeur === null || valeur === undefined) return '—'
  const total = Math.round(valeur)
  if (total < 60) return `${total} min`
  const h = Math.floor(total / 60)
  const m = total % 60
  return m === 0 ? `${h} h` : `${h} h ${String(m).padStart(2, '0')}`
}

export function dinars(valeur) {
  if (valeur === null || valeur === undefined) return '—'
  return `${Number(valeur).toFixed(3)} DT`
}
