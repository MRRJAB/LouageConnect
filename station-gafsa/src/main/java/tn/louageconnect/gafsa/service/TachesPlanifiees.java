package tn.louageconnect.gafsa.service;

import java.util.List;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/**
 * Tâches de fond de la station.
 *
 * <p>Le balayage des réservations expirées libère les places des voyageurs qui
 * ne se sont pas présentés dans le délai : un véhicule complet en réservations
 * ne reste jamais bloqué indéfiniment.</p>
 */
@Component
public class TachesPlanifiees {

    private static final Logger JOURNAL = LoggerFactory.getLogger(TachesPlanifiees.class);

    private final ReservationService reservations;

    public TachesPlanifiees(ReservationService reservations) {
        this.reservations = reservations;
    }

    @Scheduled(fixedDelayString = "${station.intervalle-expiration-ms:5000}",
               initialDelay = 5000)
    public void balayerExpirations() {
        try {
            List<String> expirees = reservations.balayerExpirations();
            if (!expirees.isEmpty()) {
                JOURNAL.info("Réservations expirées, places libérées : {}", expirees);
            }
        } catch (RuntimeException exception) {
            JOURNAL.warn("Balayage des expirations interrompu : {}", exception.getMessage());
        }
    }
}
