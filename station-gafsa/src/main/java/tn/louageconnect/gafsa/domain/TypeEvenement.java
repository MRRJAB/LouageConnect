package tn.louageconnect.gafsa.domain;

/** Événements métier publiés vers LouageConnect par Webhook HTTP. */
public enum TypeEvenement {

    ReservationCreee,
    ReservationConfirmee,
    ReservationAnnulee,
    ReservationExpiree,
    PassagerEnregistre,
    CheckInEffectue,
    LouagePresqueComplet,
    LouageComplet,
    LouagePretAuDepart,
    LouageParti,
    LouageArrive;

    /** Événement associé à l'entrée dans un état de louage, s'il existe. */
    public static TypeEvenement pourEtat(EtatLouage etat) {
        return switch (etat) {
            case PRESQUE_COMPLET -> LouagePresqueComplet;
            case COMPLET -> LouageComplet;
            case PRET_A_PARTIR -> LouagePretAuDepart;
            case EN_TRAJET -> LouageParti;
            case ARRIVE -> LouageArrive;
            default -> null;
        };
    }
}
