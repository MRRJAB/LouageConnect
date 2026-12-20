// Crochets React partagés : chargement de ressources distantes, session,
// et canal temps réel avec rattrapage après coupure.

import { useCallback, useEffect, useRef, useState } from 'react'
import { ErreurService } from './api/client.js'

/**
 * Charge une ressource distante et suit son état honnêtement : « en cours »,
 * « échec » (avec le message du service) ou « chargée » avec l'heure de la
 * dernière réussite. Une valeur affichée est toujours datée.
 */
export function useRessource(chargeur, dependances = [], { auto = true, intervalle = 0 } = {}) {
  const [donnees, setDonnees] = useState(null)
  const [erreur, setErreur] = useState(null)
  const [enCours, setEnCours] = useState(false)
  const [chargeeLe, setChargeeLe] = useState(null)
  const vivant = useRef(true)
  const chargeurRef = useRef(chargeur)
  chargeurRef.current = chargeur

  useEffect(() => {
    vivant.current = true
    return () => {
      vivant.current = false
    }
  }, [])

  const recharger = useCallback(async () => {
    setEnCours(true)
    try {
      const resultat = await chargeurRef.current()
      if (!vivant.current) return resultat
      setDonnees(resultat)
      setErreur(null)
      setChargeeLe(new Date())
      return resultat
    } catch (exception) {
      if (vivant.current) {
        setErreur(exception instanceof ErreurService ? exception : new ErreurService(exception.message))
      }
      throw exception
    } finally {
      if (vivant.current) setEnCours(false)
    }
  }, [])

  useEffect(() => {
    if (!auto) return undefined
    recharger().catch(() => {})
    if (!intervalle) return undefined
    const minuteur = setInterval(() => recharger().catch(() => {}), intervalle)
    return () => clearInterval(minuteur)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...dependances, auto, intervalle])

  return { donnees, erreur, enCours, chargeeLe, recharger, setDonnees }
}

/**
 * Session persistée dans le navigateur (jeton d'un voyageur ou d'un agent).
 *
 * Un jeton conservé ici peut avoir cessé d'être accepté par le service : il a
 * expiré, ou le compte a disparu lors d'une réinitialisation. Le navigateur ne
 * peut pas le savoir seul — la signature reste valide. `verifier` est donc
 * appelé une fois à l'ouverture de l'espace : c'est le service qui tranche.
 * Si la réponse est 401 ou 403, la session est fermée et le motif affiché, au
 * lieu de laisser une interface qui dit « bonjour » pendant que chaque appel
 * échoue.
 */
export function useSession(cle, { verifier = null } = {}) {
  const [session, setSession] = useState(() => {
    try {
      const brut = window.localStorage.getItem(cle)
      return brut ? JSON.parse(brut) : null
    } catch {
      return null
    }
  })
  const [motifFermeture, setMotifFermeture] = useState(null)
  const [verifiee, setVerifiee] = useState(false)
  const verifierRef = useRef(verifier)
  verifierRef.current = verifier

  // La clé identifie le compte : celle d'un agent porte le nom de sa station.
  // Si elle change alors que le crochet reste monté, la session lue au
  // montage n'est plus la bonne — il faut relire, et refaire vérifier par le
  // service qui vient d'être désigné.
  const premiereCle = useRef(cle)
  useEffect(() => {
    if (premiereCle.current === cle) return
    premiereCle.current = cle
    let reprise = null
    try {
      const brut = window.localStorage.getItem(cle)
      reprise = brut ? JSON.parse(brut) : null
    } catch {
      reprise = null
    }
    setSession(reprise)
    setMotifFermeture(null)
    setVerifiee(false)
  }, [cle])

  const ouvrir = useCallback(
    (valeur) => {
      window.localStorage.setItem(cle, JSON.stringify(valeur))
      setMotifFermeture(null)
      setVerifiee(true)
      setSession(valeur)
    },
    [cle],
  )

  const fermer = useCallback(
    (motif) => {
      window.localStorage.removeItem(cle)
      setSession(null)
      // Appelé comme gestionnaire de clic, l'argument est un événement :
      // seul un motif textuel est retenu.
      setMotifFermeture(typeof motif === 'string' ? motif : null)
    },
    [cle],
  )

  const jeton = session ? session.access_token : null

  useEffect(() => {
    if (!jeton || !verifierRef.current || verifiee) return undefined
    let vivant = true
    Promise.resolve(verifierRef.current(session))
      .then(() => {
        if (vivant) setVerifiee(true)
      })
      .catch((exception) => {
        if (!vivant) return
        const refuse =
          exception instanceof ErreurService &&
          (exception.statut === 401 || exception.statut === 403)
        if (refuse) {
          fermer(
            'Votre session n’est plus acceptée par le service (jeton expiré ou compte ' +
              'réinitialisé). Reconnectez-vous.',
          )
        } else {
          // Service injoignable : la session n'est pas en cause, on la garde.
          setVerifiee(true)
        }
      })
    return () => {
      vivant = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jeton, verifiee, fermer])

  return [session, ouvrir, fermer, { motifFermeture, verifiee }]
}

/**
 * Canal temps réel.
 *
 * La plateforme persiste chaque notification avant de la diffuser ; à la
 * reconnexion, ce crochet redemande ce qui a été émis depuis le dernier
 * identifiant reçu. La coupure ne laisse donc aucun trou, sans que le
 * serveur ait à mémoriser l'état de chaque client.
 */
export function useTempsReel(adresse, { actif = true, memoire = 200, surRattrapage = null } = {}) {
  const [etat, setEtat] = useState('FERME')
  const [messages, setMessages] = useState([])
  const [derniereCoupure, setDerniereCoupure] = useState(null)
  const [nbReconnexions, setNbReconnexions] = useState(0)
  const dernierId = useRef(0)
  const socket = useRef(null)
  const minuteur = useRef(null)
  const rattrapageRef = useRef(surRattrapage)
  rattrapageRef.current = surRattrapage

  const ajouter = useCallback(
    (message) => {
      setMessages((anciens) => [message, ...anciens].slice(0, memoire))
    },
    [memoire],
  )

  useEffect(() => {
    if (!actif) {
      setEtat('INACTIF')
      return undefined
    }
    let ferme = false

    const connecter = () => {
      setEtat('CONNEXION')
      let ws
      try {
        ws = new WebSocket(adresse)
      } catch {
        setEtat('ECHEC')
        minuteur.current = setTimeout(connecter, 3000)
        return
      }
      socket.current = ws

      ws.onopen = async () => {
        setEtat('OUVERT')
        // Rattrapage : ce qui a été émis pendant l'absence est redemandé.
        if (dernierId.current > 0 && rattrapageRef.current) {
          try {
            const rattrapees = await rattrapageRef.current(dernierId.current)
            for (const notification of rattrapees || []) {
              dernierId.current = Math.max(dernierId.current, notification.id || 0)
              ajouter({
                canal: 'voyageur',
                type: 'NOTIFICATION',
                rattrapee: true,
                horodatage: notification.cree_le,
                donnees: notification,
              })
            }
          } catch {
            /* le rattrapage sera retenté à la prochaine reconnexion */
          }
        }
      }

      ws.onmessage = (evenement) => {
        let message
        try {
          message = JSON.parse(evenement.data)
        } catch {
          return
        }
        if (message.type === 'BIENVENUE') {
          const id = message.donnees?.dernier_id_notification
          if (dernierId.current === 0 && typeof id === 'number') dernierId.current = id
          return
        }
        if (message.type === 'PONG') return
        if (message.type === 'NOTIFICATION' && message.donnees?.id) {
          dernierId.current = Math.max(dernierId.current, message.donnees.id)
        }
        ajouter(message)
      }

      ws.onclose = () => {
        if (ferme) return
        setEtat('COUPE')
        setDerniereCoupure(new Date())
        setNbReconnexions((n) => n + 1)
        minuteur.current = setTimeout(connecter, 2000)
      }

      ws.onerror = () => setEtat('ECHEC')
    }

    connecter()
    return () => {
      ferme = true
      if (minuteur.current) clearTimeout(minuteur.current)
      if (socket.current) socket.current.close()
      setEtat('FERME')
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [adresse, actif])

  const vider = useCallback(() => setMessages([]), [])

  return { etat, messages, vider, derniereCoupure, nbReconnexions, dernierId: dernierId.current }
}
