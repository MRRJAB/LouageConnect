// Application unique regroupant les quatre espaces de LouageConnect.
//
// Les espaces sont volontairement cloisonnés par leur interlocuteur :
//
//   voyageur   → plateforme LouageConnect (port 8000)
//   agent Gafsa → station de Gafsa        (port 8081, contrat SOAP)
//   agent Sfax  → station de Sfax         (port 8082, contrat REST)
//   technique   → plateforme, pour observer l'intégration
//
// La navigation se fait par le fragment d'URL, sans bibliothèque de routage :
// chaque espace garde ainsi une adresse partageable.

import { useEffect, useState } from 'react'
import { ADRESSE_PLATEFORME, STATIONS } from './api/services.js'
import EspaceAgent from './espaces/EspaceAgent.jsx'
import EspaceTechnique from './espaces/EspaceTechnique.jsx'
import EspaceVoyageur from './espaces/EspaceVoyageur.jsx'

const ESPACES = [
  {
    cle: 'voyageur',
    libelle: 'Espace voyageur',
    cible: 'plateforme :8000',
    rendu: () => <EspaceVoyageur />,
  },
  {
    cle: 'agent-gafsa',
    libelle: 'Agent — Gafsa',
    cible: 'station SOAP :8081',
    rendu: () => <EspaceAgent station={STATIONS.gafsa} />,
  },
  {
    cle: 'agent-sfax',
    libelle: 'Agent — Sfax',
    cible: 'station REST :8082',
    rendu: () => <EspaceAgent station={STATIONS.sfax} />,
  },
  {
    cle: 'technique',
    libelle: 'Tableau de bord technique',
    cible: 'supervision :8000',
    rendu: () => <EspaceTechnique />,
  },
]

function espaceDepuisUrl() {
  const fragment = window.location.hash.replace(/^#\/?/, '')
  return ESPACES.some((e) => e.cle === fragment) ? fragment : 'voyageur'
}

export default function App() {
  const [actif, setActif] = useState(espaceDepuisUrl)

  useEffect(() => {
    const surChangement = () => setActif(espaceDepuisUrl())
    window.addEventListener('hashchange', surChangement)
    return () => window.removeEventListener('hashchange', surChangement)
  }, [])

  const choisir = (cle) => {
    window.location.hash = `#/${cle}`
    setActif(cle)
  }

  const espace = ESPACES.find((e) => e.cle === actif) || ESPACES[0]

  return (
    <div className="appli">
      <header className="entete">
        <div className="entete__haut">
          <div>
            <h1>LouageConnect</h1>
            <p className="entete__accroche">
              Coordination des stations de louage par services Web — SOAP, REST, orchestration
              Saga et supervision.
            </p>
          </div>
          <p className="entete__accroche">
            Plateforme : <span className="mono">{ADRESSE_PLATEFORME}</span>
          </p>
        </div>
        <nav className="onglets" aria-label="Espaces de l’application">
          {ESPACES.map((candidat) => (
            <button
              key={candidat.cle}
              type="button"
              className={candidat.cle === actif ? 'onglet onglet--actif' : 'onglet'}
              onClick={() => choisir(candidat.cle)}
              aria-current={candidat.cle === actif ? 'page' : undefined}
            >
              {candidat.libelle}
              <span className="onglet__cible">{candidat.cible}</span>
            </button>
          ))}
        </nav>
      </header>

      {/* La clé force le remontage à chaque changement d'espace : deux stations
          différentes ne doivent jamais partager une session ni des données
          déjà chargées. */}
      <main className="contenu" key={espace.cle}>
        {espace.rendu()}
      </main>

      <footer className="pied">
        Les espaces agents s’adressent directement à leur station et continuent de fonctionner
        lorsque la plateforme est arrêtée : c’est l’autonomie des services. L’espace voyageur, lui,
        dépend de la plateforme, puisque c’est elle qui compose une offre que nulle station ne
        possède seule.
      </footer>
    </div>
  )
}
