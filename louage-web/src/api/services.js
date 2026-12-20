// Catalogue des services Web consommés par les interfaces.
//
// Trois services indépendants, trois adresses distinctes :
//
//  * la plateforme LouageConnect, qu'interrogent l'espace voyageur et le
//    tableau de bord technique ;
//  * la station de Gafsa et la station de Sfax, qu'interrogent directement
//    leurs espaces agents respectifs.
//
// Ce dernier point est volontaire : un agent de station doit pouvoir
// travailler même si la plateforme est arrêtée. Les espaces agents
// n'adressent donc jamais la plateforme.

import { creerClient } from './client.js'

const ADRESSES = {
  plateforme: import.meta.env.VITE_PLATEFORME_URL || 'http://127.0.0.1:8000',
  gafsa: import.meta.env.VITE_STATION_GAFSA_URL || 'http://127.0.0.1:8081',
  sfax: import.meta.env.VITE_STATION_SFAX_URL || 'http://127.0.0.1:8082',
}

export const plateforme = creerClient(ADRESSES.plateforme)

/** Adresse des canaux temps réel de la plateforme. */
export function adresseTempsReel(canal) {
  const base = ADRESSES.plateforme.replace(/^http/, 'ws').replace(/\/$/, '')
  return `${base}/ws/${canal}`
}

/**
 * Description d'une station partenaire du point de vue de son espace agent.
 *
 * `prefixe` absorbe la seule différence de forme entre les deux façades :
 * Gafsa publie la sienne sous « /agent », Sfax à la racine de son API REST.
 * Les chemins métier, eux, sont identiques — ce qui montre que l'adaptation
 * est bien une question de contrat, pas de fonctionnalité.
 */
export const STATIONS = {
  gafsa: {
    id: 'gafsa',
    nom: 'Station de Gafsa',
    ville: 'Gafsa',
    protocole: 'SOAP',
    description:
      'Services Web SOAP 1.1 décrits par un WSDL et un schéma XSD. ' +
      'La façade JSON de cet espace agent est servie par la même application.',
    base: ADRESSES.gafsa,
    prefixe: '/agent',
    contrat: '/ws/station.wsdl',
    schema: '/ws/station-gafsa.xsd',
    pointAcces: '/ws',
    documentation: null,
    agentDemo: 'agent.gafsa',
    client: creerClient(ADRESSES.gafsa),
  },
  sfax: {
    id: 'sfax',
    nom: 'Station de Sfax',
    ville: 'Sfax',
    protocole: 'REST',
    description:
      'Services Web REST décrits par un document OpenAPI 3, avec ' +
      'documentation interactive publiée par la station elle-même.',
    base: ADRESSES.sfax,
    prefixe: '',
    contrat: '/openapi.json',
    schema: null,
    pointAcces: '/',
    documentation: '/docs',
    agentDemo: 'agent.sfax',
    client: creerClient(ADRESSES.sfax),
  },
}

/** Appel d'une opération de la façade agent d'une station. */
export function appelerStation(station, chemin, options = {}) {
  const { methode = 'GET', corps, ...reste } = options
  const complet = `${station.prefixe}${chemin}`
  switch (methode) {
    case 'POST':
      return station.client.post(complet, corps, reste)
    case 'PATCH':
      return station.client.patch(complet, corps, reste)
    case 'PUT':
      return station.client.put(complet, corps, reste)
    case 'DELETE':
      return station.client.supprimer(complet, reste)
    default:
      return station.client.get(complet, reste)
  }
}

export const ADRESSE_PLATEFORME = ADRESSES.plateforme
