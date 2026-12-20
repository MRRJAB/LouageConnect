// Appels HTTP vers les services Web, avec remontée fidèle des erreurs.
//
// Aucune donnée n'est inventée ici : quand un service répond une erreur, le
// message du service est présenté tel quel à l'utilisateur. Quand un service
// est injoignable, l'interface le dit — elle n'affiche pas d'anciennes
// valeurs comme si elles étaient fraîches.

export class ErreurService extends Error {
  constructor(message, { statut = null, code = null, details = null, adresse = null } = {}) {
    super(message)
    this.name = 'ErreurService'
    this.statut = statut
    this.code = code
    this.details = details
    this.adresse = adresse
  }
}

/** Identifiant de corrélation : il relie l'action du navigateur aux appels
 *  SOAP et REST que la plateforme émettra ensuite. */
export function nouvelleCorrelation(prefixe = 'web') {
  const hasard = Math.random().toString(36).slice(2, 10)
  return `${prefixe}-${Date.now().toString(36)}-${hasard}`
}

function messageDepuisCorps(corps, reponse) {
  if (corps && typeof corps === 'object') {
    if (corps.erreur && corps.erreur.message) return corps.erreur
    if (corps.detail && typeof corps.detail === 'string') {
      return { message: corps.detail, code: null, details: null }
    }
    if (Array.isArray(corps.detail)) {
      // Erreurs de validation renvoyées par FastAPI.
      const champs = corps.detail
        .map((e) => `${(e.loc || []).slice(1).join('.')} : ${e.msg}`)
        .join(' ; ')
      return { message: `Requête invalide — ${champs}`, code: 'REQUETE_INVALIDE', details: corps.detail }
    }
    if (corps.message) return { message: corps.message, code: corps.code || null, details: null }
  }
  return { message: `Le service a répondu ${reponse.status} ${reponse.statusText}.`, code: null, details: null }
}

/**
 * Exécute un appel HTTP et renvoie le corps décodé.
 * @param {string} base      adresse racine du service
 * @param {string} chemin    chemin de la ressource
 * @param {object} options   methode, corps, parametres, jeton, cleApi, correlation
 */
export async function appeler(base, chemin, options = {}) {
  const {
    methode = 'GET',
    corps = null,
    parametres = null,
    jeton = null,
    cleApi = null,
    correlation = null,
    cleIdempotence = null,
  } = options

  const url = new URL(base.replace(/\/$/, '') + chemin)
  if (parametres) {
    for (const [cle, valeur] of Object.entries(parametres)) {
      if (valeur === undefined || valeur === null || valeur === '') continue
      url.searchParams.set(cle, String(valeur))
    }
  }

  const entetes = { Accept: 'application/json' }
  if (corps !== null) entetes['Content-Type'] = 'application/json; charset=utf-8'
  if (jeton) entetes.Authorization = `Bearer ${jeton}`
  if (cleApi) entetes['X-API-Key'] = cleApi
  if (correlation) entetes['X-Correlation-Id'] = correlation
  if (cleIdempotence) entetes['Idempotency-Key'] = cleIdempotence

  const debut = performance.now()
  let reponse
  try {
    reponse = await fetch(url, {
      method: methode,
      headers: entetes,
      body: corps === null ? undefined : JSON.stringify(corps),
    })
  } catch (erreur) {
    throw new ErreurService(
      `Service injoignable à l'adresse ${url.origin} (${erreur.message}). ` +
        `Vérifiez qu'il est démarré.`,
      { adresse: url.origin },
    )
  }
  const duree = performance.now() - debut

  if (reponse.status === 204) return { duree_ms: duree }

  const typeContenu = reponse.headers.get('content-type') || ''
  let charge = null
  if (typeContenu.includes('application/json')) {
    charge = await reponse.json().catch(() => null)
  } else {
    charge = await reponse.text().catch(() => null)
  }

  if (!reponse.ok) {
    const { message, code, details } = messageDepuisCorps(charge, reponse)
    throw new ErreurService(message, {
      statut: reponse.status,
      code,
      details,
      adresse: url.origin,
    })
  }

  if (charge && typeof charge === 'object' && !Array.isArray(charge)) {
    // La durée mesurée côté navigateur complète celle mesurée par la
    // plateforme : les deux sont réelles, aucune n'est estimée.
    Object.defineProperty(charge, '_duree_navigateur_ms', {
      value: Math.round(duree * 100) / 100,
      enumerable: false,
    })
  }
  return charge
}

/** Fabrique un client lié à une adresse de service. */
export function creerClient(base) {
  return {
    base,
    get: (chemin, options = {}) => appeler(base, chemin, { ...options, methode: 'GET' }),
    post: (chemin, corps, options = {}) =>
      appeler(base, chemin, { ...options, methode: 'POST', corps: corps ?? null }),
    patch: (chemin, corps, options = {}) =>
      appeler(base, chemin, { ...options, methode: 'PATCH', corps: corps ?? null }),
    put: (chemin, corps, options = {}) =>
      appeler(base, chemin, { ...options, methode: 'PUT', corps: corps ?? null }),
    supprimer: (chemin, options = {}) => appeler(base, chemin, { ...options, methode: 'DELETE' }),
  }
}
