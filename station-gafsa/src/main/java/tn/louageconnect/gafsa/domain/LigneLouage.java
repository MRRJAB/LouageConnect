package tn.louageconnect.gafsa.domain;

/**
 * Projection d'un louage et de son contexte (véhicule, chauffeur, destination).
 *
 * <p>Comptabilité des places :
 * {@code capacite = libres + bloquees + reservees + occupees}.</p>
 */
public record LigneLouage(
        long id,
        int vehiculeId,
        int destinationId,
        String etat,
        int positionFile,
        int capacite,
        int placesBloquees,
        int placesReservees,
        int placesOccupees,
        String creeLe,
        String remplissageDebutLe,
        String departLe,
        String arriveeLe,
        String immatriculation,
        String modele,
        String chauffeurNom,
        String destination,
        double tarifDt,
        int dureeMinutes,
        double distanceKm) {

    public int placesLibres() {
        return capacite - (placesBloquees + placesReservees + placesOccupees);
    }

    public EtatLouage etatEnum() {
        return EtatLouage.depuis(etat);
    }

    /** Identifiant global « gafsa:&lt;id&gt; ». */
    public String idGlobal(String stationId) {
        return stationId + ":" + id;
    }
}
