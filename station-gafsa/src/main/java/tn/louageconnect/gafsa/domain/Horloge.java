package tn.louageconnect.gafsa.domain;

import java.time.Duration;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.time.temporal.ChronoUnit;
import java.util.LinkedHashMap;
import java.util.Map;

import org.springframework.stereotype.Component;

/**
 * Horloge de la station.
 *
 * <p>En fonctionnement normal c'est l'horloge système. Pendant une simulation
 * accélérée, le simulateur configure la même référence et la même vitesse sur
 * les trois applications, afin que les délais d'expiration, de présentation et
 * de départ restent cohérents entre elles.</p>
 *
 * <p>Toutes les dates persistées sont des chaînes ISO-8601 en UTC.</p>
 */
@Component
public class Horloge {

    /**
     * Forme canonique des dates persistees et publiees : les secondes et les
     * millisecondes sont toujours presentes, contrairement a
     * {@code OffsetDateTime.toString()} qui les omet lorsqu'elles sont nulles.
     * C'est la forme exigee par {@code xs:dateTime} et celle produite par la
     * station de Sfax, ce qui garde les deux contrats comparables.
     */
    public static final DateTimeFormatter FORMAT_ISO =
            DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss.SSSXXX");

    private volatile Instant referenceReelle;
    private volatile Instant referenceSimulee;
    private volatile double vitesse = 1.0;

    public synchronized Map<String, Object> configurer(OffsetDateTime reference, double vitesse) {
        if (vitesse <= 0) {
            throw new ErreurMetier("REQUETE_INVALIDE",
                    "La vitesse de simulation doit être strictement positive.");
        }
        this.referenceReelle = Instant.now();
        this.referenceSimulee = reference.toInstant();
        this.vitesse = vitesse;
        return etat();
    }

    public synchronized Map<String, Object> reinitialiser() {
        this.referenceReelle = null;
        this.referenceSimulee = null;
        this.vitesse = 1.0;
        return etat();
    }

    public boolean estSimulee() {
        return referenceSimulee != null;
    }

    public double getVitesse() {
        return vitesse;
    }

    /** Instant courant selon l'horloge active. */
    public OffsetDateTime maintenant() {
        Instant refSimulee = this.referenceSimulee;
        Instant refReelle = this.referenceReelle;
        if (refSimulee == null || refReelle == null) {
            return OffsetDateTime.now(ZoneOffset.UTC);
        }
        long ecouleMillis = Duration.between(refReelle, Instant.now()).toMillis();
        long simuleMillis = Math.round(ecouleMillis * vitesse);
        return refSimulee.plusMillis(simuleMillis).atOffset(ZoneOffset.UTC);
    }

    public String iso() {
        return iso(maintenant());
    }

    public String iso(OffsetDateTime moment) {
        return moment == null ? null : moment.withOffsetSameInstant(ZoneOffset.UTC)
                .truncatedTo(ChronoUnit.MILLIS).format(FORMAT_ISO);
    }

    public String isoDans(long secondes) {
        return iso(maintenant().plusSeconds(secondes));
    }

    public static OffsetDateTime depuisIso(String valeur) {
        if (valeur == null || valeur.isBlank()) {
            return null;
        }
        try {
            return OffsetDateTime.parse(valeur).withOffsetSameInstant(ZoneOffset.UTC);
        } catch (DateTimeParseException exception) {
            try {
                return Instant.parse(valeur).atOffset(ZoneOffset.UTC);
            } catch (DateTimeParseException autre) {
                throw new ErreurMetier("REQUETE_INVALIDE",
                        "Date invalide (format ISO-8601 attendu) : " + valeur);
            }
        }
    }

    /** Vrai si l'échéance ISO fournie est atteinte ou dépassée. */
    public boolean estDepasse(String echeanceIso) {
        OffsetDateTime echeance = depuisIso(echeanceIso);
        return echeance != null && !maintenant().isBefore(echeance);
    }

    /** Jour de la semaine, 0 = lundi (cohérent avec la station de Sfax). */
    public int jourSemaine() {
        return maintenant().getDayOfWeek().getValue() - 1;
    }

    public int creneauHoraire() {
        return maintenant().getHour();
    }

    public Map<String, Object> etat() {
        Map<String, Object> etat = new LinkedHashMap<>();
        etat.put("mode", estSimulee() ? "SIMULE" : "REEL");
        etat.put("vitesse", vitesse);
        etat.put("reference_simulee", referenceSimulee == null
                ? null : iso(referenceSimulee.atOffset(ZoneOffset.UTC)));
        etat.put("maintenant", iso());
        return etat;
    }
}
