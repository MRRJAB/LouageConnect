package tn.louageconnect.gafsa.domain;

import java.util.EnumSet;
import java.util.Map;
import java.util.Set;

/**
 * Cycle de vie d'un louage et transitions autorisées.
 *
 * <p>Distinction essentielle : {@link #COMPLET} signifie que toutes les places
 * sont attribuées (réservations comprises), tandis que {@link #PRET_A_PARTIR}
 * signifie que tous les passagers sont physiquement présents.</p>
 */
public enum EtatLouage {

    /** Dans la file d'attente, pas encore en remplissage. */
    EN_ATTENTE,
    /** En tête de file : accepte des places. */
    EN_REMPLISSAGE,
    /** Places libres inférieures ou égales au seuil configuré, mais non nulles. */
    PRESQUE_COMPLET,
    /** Plus aucune place libre : toutes les places sont attribuées. */
    COMPLET,
    /** Tous les passagers attribués sont physiquement présents. */
    PRET_A_PARTIR,
    EN_TRAJET,
    ARRIVE,
    INDISPONIBLE;

    /** États dans lesquels le louage accepte de nouvelles places. */
    public static final Set<EtatLouage> RESERVABLES =
            EnumSet.of(EN_REMPLISSAGE, PRESQUE_COMPLET);

    /** États pour lesquels l'état est déduit du remplissage. */
    public static final Set<EtatLouage> EN_COURS_DE_REMPLISSAGE =
            EnumSet.of(EN_REMPLISSAGE, PRESQUE_COMPLET, COMPLET, PRET_A_PARTIR);

    private static final Map<EtatLouage, Set<EtatLouage>> TRANSITIONS = Map.of(
            EN_ATTENTE, EnumSet.of(EN_REMPLISSAGE, INDISPONIBLE),
            EN_REMPLISSAGE, EnumSet.of(PRESQUE_COMPLET, COMPLET, PRET_A_PARTIR, EN_TRAJET, INDISPONIBLE),
            PRESQUE_COMPLET, EnumSet.of(EN_REMPLISSAGE, COMPLET, PRET_A_PARTIR, EN_TRAJET, INDISPONIBLE),
            COMPLET, EnumSet.of(EN_REMPLISSAGE, PRESQUE_COMPLET, PRET_A_PARTIR, EN_TRAJET, INDISPONIBLE),
            PRET_A_PARTIR, EnumSet.of(EN_TRAJET, COMPLET, PRESQUE_COMPLET, INDISPONIBLE),
            EN_TRAJET, EnumSet.of(ARRIVE),
            ARRIVE, EnumSet.noneOf(EtatLouage.class),
            INDISPONIBLE, EnumSet.of(EN_ATTENTE));

    public boolean peutAllerVers(EtatLouage cible) {
        return TRANSITIONS.getOrDefault(this, Set.of()).contains(cible);
    }

    public boolean estTermine() {
        return this == EN_TRAJET || this == ARRIVE || this == INDISPONIBLE;
    }

    public static EtatLouage depuis(String valeur) {
        try {
            return EtatLouage.valueOf(valeur);
        } catch (IllegalArgumentException | NullPointerException exception) {
            throw ErreurMetier.invalide("État de louage inconnu : " + valeur);
        }
    }
}
