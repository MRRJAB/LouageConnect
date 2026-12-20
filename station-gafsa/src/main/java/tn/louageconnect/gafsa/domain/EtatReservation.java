package tn.louageconnect.gafsa.domain;

import java.util.EnumSet;
import java.util.Map;
import java.util.Set;

/**
 * Cycle de vie d'une réservation.
 *
 * <pre>
 * TEMPORAIRE -&gt; CONFIRMEE -&gt; CHECK_IN_EFFECTUE -&gt; UTILISEE
 *      |            |                |
 *      +--&gt; ANNULEE / EXPIREE &lt;------+
 * </pre>
 */
public enum EtatReservation {

    /** Place bloquée temporairement, en attente de confirmation. */
    TEMPORAIRE,
    /** Place réservée : le voyageur est attendu avant la fin du délai. */
    CONFIRMEE,
    /** Le voyageur est présent à la station : il occupe sa place. */
    CHECK_IN_EFFECTUE,
    /** Le louage est parti avec le voyageur. */
    UTILISEE,
    ANNULEE,
    EXPIREE;

    private static final Map<EtatReservation, Set<EtatReservation>> TRANSITIONS = Map.of(
            TEMPORAIRE, EnumSet.of(CONFIRMEE, ANNULEE, EXPIREE),
            CONFIRMEE, EnumSet.of(CHECK_IN_EFFECTUE, ANNULEE, EXPIREE),
            CHECK_IN_EFFECTUE, EnumSet.of(UTILISEE, ANNULEE),
            UTILISEE, EnumSet.noneOf(EtatReservation.class),
            ANNULEE, EnumSet.noneOf(EtatReservation.class),
            EXPIREE, EnumSet.noneOf(EtatReservation.class));

    public boolean peutAllerVers(EtatReservation cible) {
        return TRANSITIONS.getOrDefault(this, Set.of()).contains(cible);
    }

    /** Colonne de comptabilité des places associée à cet état. */
    public String colonnePlaces() {
        return switch (this) {
            case TEMPORAIRE -> "places_bloquees";
            case CONFIRMEE -> "places_reservees";
            case CHECK_IN_EFFECTUE -> "places_occupees";
            default -> null;
        };
    }

    public static EtatReservation depuis(String valeur) {
        try {
            return EtatReservation.valueOf(valeur);
        } catch (IllegalArgumentException | NullPointerException exception) {
            throw ErreurMetier.invalide("État de réservation inconnu : " + valeur);
        }
    }
}
