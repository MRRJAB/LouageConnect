package tn.louageconnect.gafsa.domain;

/** Projection d'une réservation et de son contexte (louage, destination, tarif). */
public record LigneReservation(
        long id,
        String code,
        long louageId,
        String nomPassager,
        String telephone,
        int nbPlaces,
        String etat,
        String source,
        String cleIdempotence,
        String correlationId,
        String creeLe,
        String expireLe,
        String confirmeLe,
        String checkinLe,
        String clotureLe,
        String motif,
        String destination,
        double tarifDt,
        int capacite) {

    public EtatReservation etatEnum() {
        return EtatReservation.depuis(etat);
    }

    public double tarifTotal() {
        return Math.round(tarifDt * nbPlaces * 1000.0) / 1000.0;
    }
}
