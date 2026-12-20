package tn.louageconnect.gafsa.service;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import tn.louageconnect.gafsa.config.ParametresStation;
import tn.louageconnect.gafsa.domain.ErreurMetier;
import tn.louageconnect.gafsa.domain.EtatLouage;
import tn.louageconnect.gafsa.domain.EtatReservation;
import tn.louageconnect.gafsa.domain.Horloge;
import tn.louageconnect.gafsa.domain.LigneLouage;
import tn.louageconnect.gafsa.domain.LigneReservation;
import tn.louageconnect.gafsa.domain.TypeEvenement;
import tn.louageconnect.gafsa.repository.StationRepository;

/**
 * Cycle de vie des réservations de la station de Gafsa.
 *
 * <p>Toutes les opérations sensibles sont idempotentes : rejouer une
 * confirmation, une annulation ou une création portant la même clé
 * d'idempotence ne produit jamais de double effet. C'est indispensable au
 * pattern Saga de LouageConnect, qui peut relancer une étape dont la réponse a
 * été perdue.</p>
 */
@Service
public class ReservationService {

    /** Réservation créée, avec indication d'un éventuel rejeu idempotent. */
    public record ResultatReservation(LigneReservation reservation, boolean dejaExistante) {
    }

    private final StationRepository depot;
    private final ParametresStation parametres;
    private final Horloge horloge;
    private final EvenementService evenements;
    private final LouageService louages;
    private final SecuriteService securite;

    public ReservationService(StationRepository depot, ParametresStation parametres,
                              Horloge horloge, EvenementService evenements,
                              LouageService louages, SecuriteService securite) {
        this.depot = depot;
        this.parametres = parametres;
        this.horloge = horloge;
        this.evenements = evenements;
        this.louages = louages;
        this.securite = securite;
    }

    public LigneReservation obtenir(String code) {
        return depot.reservationParCode(code).orElseThrow(() ->
                ErreurMetier.introuvable("Réservation « " + code + " » introuvable."));
    }

    // ------------------------------------------------------------------ //
    // Création : blocage temporaire de places
    // ------------------------------------------------------------------ //
    @Transactional
    public ResultatReservation creer(String louageIdentifiant, String nomPassager, int nbPlaces,
                                     String telephone, String source, String correlationId,
                                     String cleIdempotence) {
        int maximum = parametres.getRegles().getPlacesMaxParReservation();
        if (nbPlaces > maximum) {
            throw ErreurMetier.invalide("Maximum " + maximum + " places par réservation.")
                    .avec("nb_places_max", maximum);
        }
        if (cleIdempotence != null && !cleIdempotence.isBlank()) {
            Optional<LigneReservation> existante =
                    depot.reservationParCleIdempotence(cleIdempotence);
            if (existante.isPresent()) {
                return new ResultatReservation(existante.get(), true);
            }
        }

        long louageId = louages.idLocal(louageIdentifiant);
        LigneLouage louage = depot.louage(louageId).orElseThrow(() ->
                ErreurMetier.introuvable("Louage « " + louageIdentifiant + " » introuvable."));
        EtatLouage etat = louage.etatEnum();
        if (etat == EtatLouage.EN_TRAJET || etat == EtatLouage.ARRIVE) {
            throw new ErreurMetier("LOUAGE_DEJA_PARTI",
                    "Le louage est déjà parti (état " + etat + ").").avec("etat", etat);
        }
        if (!EtatLouage.RESERVABLES.contains(etat)) {
            throw new ErreurMetier("LOUAGE_NON_RESERVABLE",
                    "Le louage est dans l'état " + etat
                            + " et n'accepte pas de réservation.").avec("etat", etat);
        }
        int libres = louage.placesLibres();
        if (nbPlaces > libres) {
            throw new ErreurMetier("CAPACITE_DEPASSEE",
                    nbPlaces + " place(s) demandée(s) pour " + libres + " place(s) libre(s).")
                    .avec("places_libres", libres).avec("places_demandees", nbPlaces);
        }
        String sourceEffective = (source == null || source.isBlank()) ? "EN_LIGNE" : source;
        if ("EN_LIGNE".equals(sourceEffective)) {
            int restant = louages.quotaEnLigneRestant(louageId, louage.capacite());
            if (nbPlaces > restant) {
                throw new ErreurMetier("QUOTA_EN_LIGNE_ATTEINT",
                        "Quota de réservation en ligne atteint : " + restant
                                + " place(s) encore réservable(s) en ligne sur ce louage.")
                        .avec("quota_restant", restant)
                        .avec("quota_total", louages.quotaEnLigneMax(louage.capacite()));
            }
        }

        String code = securite.nouveauCodeReservation();
        while (depot.codeExiste(code)) {
            code = securite.nouveauCodeReservation();
        }
        depot.ajusterPlaces(louageId, "places_bloquees", nbPlaces);
        String expireLe = horloge.isoDans(parametres.getRegles().getDureeBlocageSecondes());
        depot.jdbc().update("""
                INSERT INTO reservations
                    (code, louage_id, nom_passager, telephone, nb_places, etat, source,
                     cle_idempotence, correlation_id, cree_le, expire_le)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)
                """, code, louageId, nomPassager.trim(), telephone, nbPlaces,
                EtatReservation.TEMPORAIRE.name(), sourceEffective,
                (cleIdempotence == null || cleIdempotence.isBlank()) ? null : cleIdempotence,
                correlationId, horloge.iso(), expireLe);

        Map<String, Object> donnees = new LinkedHashMap<>();
        donnees.put("code", code);
        donnees.put("louage_id", louages.idGlobal(louageId));
        donnees.put("destination", louage.destination());
        donnees.put("nb_places", nbPlaces);
        donnees.put("etat", EtatReservation.TEMPORAIRE.name());
        donnees.put("expire_le", expireLe);
        evenements.publier(TypeEvenement.ReservationCreee, donnees, correlationId);

        louages.recalculerEtat(louageId, "blocage_place", correlationId);
        return new ResultatReservation(obtenir(code), false);
    }

    // ------------------------------------------------------------------ //
    // Confirmation
    // ------------------------------------------------------------------ //
    @Transactional
    public LigneReservation confirmer(String code) {
        LigneReservation reservation = obtenir(code);
        EtatReservation etat = reservation.etatEnum();
        // Idempotence : déjà confirmée (ou au-delà) => succès sans effet.
        if (etat == EtatReservation.CONFIRMEE || etat == EtatReservation.CHECK_IN_EFFECTUE
                || etat == EtatReservation.UTILISEE) {
            return reservation;
        }
        if (etat == EtatReservation.EXPIREE) {
            throw new ErreurMetier("RESERVATION_EXPIREE",
                    "La réservation a expiré : la place a été libérée.")
                    .avec("etat", etat).avec("expire_le", reservation.expireLe());
        }
        if (etat == EtatReservation.ANNULEE) {
            throw new ErreurMetier("RESERVATION_ANNULEE", "La réservation est annulée.")
                    .avec("etat", etat);
        }
        if (horloge.estDepasse(reservation.expireLe())) {
            expirer(reservation);
            throw new ErreurMetier("RESERVATION_EXPIREE",
                    "Le délai de confirmation est dépassé : la place a été libérée.")
                    .avec("expire_le", reservation.expireLe());
        }

        LigneLouage louage = depot.louage(reservation.louageId()).orElseThrow(() ->
                ErreurMetier.introuvable("Louage de la réservation introuvable."));
        if (louage.etatEnum() == EtatLouage.EN_TRAJET || louage.etatEnum() == EtatLouage.ARRIVE) {
            throw new ErreurMetier("LOUAGE_DEJA_PARTI",
                    "Le louage est déjà parti : la réservation ne peut plus être confirmée.")
                    .avec("etat", louage.etat());
        }
        int nb = reservation.nbPlaces();
        depot.ajusterPlaces(louage.id(), "places_bloquees", -nb);
        depot.ajusterPlaces(louage.id(), "places_reservees", nb);
        String expireLe = horloge.isoDans(parametres.getRegles().getDelaiPresentationSecondes());
        depot.jdbc().update("""
                UPDATE reservations SET etat = ?, confirme_le = ?, expire_le = ? WHERE id = ?
                """, EtatReservation.CONFIRMEE.name(), horloge.iso(), expireLe, reservation.id());

        Map<String, Object> donnees = new LinkedHashMap<>();
        donnees.put("code", reservation.code());
        donnees.put("louage_id", louages.idGlobal(louage.id()));
        donnees.put("destination", louage.destination());
        donnees.put("nb_places", nb);
        donnees.put("delai_presentation_le", expireLe);
        evenements.publier(TypeEvenement.ReservationConfirmee, donnees,
                reservation.correlationId());

        louages.recalculerEtat(louage.id(), "confirmation_reservation",
                reservation.correlationId());
        return obtenir(code);
    }

    // ------------------------------------------------------------------ //
    // Check-in du voyageur présent à la station
    // ------------------------------------------------------------------ //
    @Transactional
    public LigneReservation checkIn(String code) {
        LigneReservation reservation = obtenir(code);
        EtatReservation etat = reservation.etatEnum();
        if (etat == EtatReservation.CHECK_IN_EFFECTUE || etat == EtatReservation.UTILISEE) {
            return reservation;
        }
        if (etat == EtatReservation.TEMPORAIRE) {
            throw new ErreurMetier("RESERVATION_NON_CONFIRMEE",
                    "La réservation doit être confirmée avant le check-in.").avec("etat", etat);
        }
        if (etat == EtatReservation.ANNULEE || etat == EtatReservation.EXPIREE) {
            throw new ErreurMetier("RESERVATION_" + etat.name(),
                    "Réservation " + etat.name().toLowerCase() + " : check-in impossible.")
                    .avec("etat", etat);
        }
        if (horloge.estDepasse(reservation.expireLe())) {
            expirer(reservation);
            throw new ErreurMetier("RESERVATION_EXPIREE",
                    "Le délai de présentation est dépassé : la place a été libérée.")
                    .avec("expire_le", reservation.expireLe());
        }

        LigneLouage louage = depot.louage(reservation.louageId()).orElseThrow(() ->
                ErreurMetier.introuvable("Louage de la réservation introuvable."));
        if (louage.etatEnum() == EtatLouage.EN_TRAJET || louage.etatEnum() == EtatLouage.ARRIVE) {
            throw new ErreurMetier("LOUAGE_DEJA_PARTI", "Le louage est déjà parti.")
                    .avec("etat", louage.etat());
        }
        int nb = reservation.nbPlaces();
        depot.ajusterPlaces(louage.id(), "places_reservees", -nb);
        depot.ajusterPlaces(louage.id(), "places_occupees", nb);
        String horodatage = horloge.iso();
        depot.jdbc().update("""
                UPDATE reservations SET etat = ?, checkin_le = ?, expire_le = NULL WHERE id = ?
                """, EtatReservation.CHECK_IN_EFFECTUE.name(), horodatage, reservation.id());
        depot.jdbc().update("""
                INSERT INTO passagers (louage_id, nom, nb_places, origine, reservation_id,
                                       enregistre_le)
                VALUES (?,?,?,'RESERVATION',?,?)
                """, louage.id(), reservation.nomPassager(), nb, reservation.id(), horodatage);
        depot.jdbc().update("""
                INSERT INTO arrivees_voyageurs
                    (destination_id, nb_places, arrive_le, jour_semaine, creneau_heure, origine)
                VALUES (?,?,?,?,?,'REEL')
                """, louage.destinationId(), nb, horodatage, horloge.jourSemaine(),
                horloge.creneauHoraire());

        Map<String, Object> donnees = new LinkedHashMap<>();
        donnees.put("code", reservation.code());
        donnees.put("louage_id", louages.idGlobal(louage.id()));
        donnees.put("destination", louage.destination());
        donnees.put("nb_places", nb);
        evenements.publier(TypeEvenement.CheckInEffectue, donnees, reservation.correlationId());

        louages.recalculerEtat(louage.id(), "check_in", reservation.correlationId());
        return obtenir(code);
    }

    // ------------------------------------------------------------------ //
    // Annulation : transaction compensatoire du Saga
    // ------------------------------------------------------------------ //
    @Transactional
    public LigneReservation annuler(String code, String motif) {
        LigneReservation reservation = obtenir(code);
        EtatReservation etat = reservation.etatEnum();
        // Idempotence : une annulation rejouée est un succès silencieux.
        if (etat == EtatReservation.ANNULEE || etat == EtatReservation.EXPIREE) {
            return reservation;
        }
        if (etat == EtatReservation.UTILISEE) {
            throw new ErreurMetier("RESERVATION_UTILISEE",
                    "La réservation a déjà été utilisée : annulation impossible.")
                    .avec("etat", etat);
        }
        String colonne = etat.colonnePlaces();
        depot.ajusterPlaces(reservation.louageId(), colonne, -reservation.nbPlaces());
        if (etat == EtatReservation.CHECK_IN_EFFECTUE) {
            depot.jdbc().update("DELETE FROM passagers WHERE reservation_id = ?",
                    reservation.id());
        }
        String motifEffectif = (motif == null || motif.isBlank()) ? "annulation demandée" : motif;
        depot.jdbc().update("""
                UPDATE reservations SET etat = ?, cloture_le = ?, motif = ?, expire_le = NULL
                WHERE id = ?
                """, EtatReservation.ANNULEE.name(), horloge.iso(), motifEffectif,
                reservation.id());

        Map<String, Object> donnees = new LinkedHashMap<>();
        donnees.put("code", reservation.code());
        donnees.put("louage_id", louages.idGlobal(reservation.louageId()));
        donnees.put("nb_places", reservation.nbPlaces());
        donnees.put("etat_precedent", etat.name());
        donnees.put("motif", motifEffectif);
        evenements.publier(TypeEvenement.ReservationAnnulee, donnees,
                reservation.correlationId());

        louages.recalculerEtat(reservation.louageId(), "annulation_reservation",
                reservation.correlationId());
        return obtenir(code);
    }

    // ------------------------------------------------------------------ //
    // Expiration automatique
    // ------------------------------------------------------------------ //
    private void expirer(LigneReservation reservation) {
        EtatReservation etat = reservation.etatEnum();
        String colonne = etat == EtatReservation.TEMPORAIRE
                ? "places_bloquees" : "places_reservees";
        depot.ajusterPlaces(reservation.louageId(), colonne, -reservation.nbPlaces());
        String motif = etat == EtatReservation.TEMPORAIRE
                ? "délai de confirmation dépassé"
                : "voyageur non présenté dans le délai";
        depot.jdbc().update("""
                UPDATE reservations SET etat = ?, cloture_le = ?, motif = ? WHERE id = ?
                """, EtatReservation.EXPIREE.name(), horloge.iso(), motif, reservation.id());

        Map<String, Object> donnees = new LinkedHashMap<>();
        donnees.put("code", reservation.code());
        donnees.put("louage_id", louages.idGlobal(reservation.louageId()));
        donnees.put("nb_places", reservation.nbPlaces());
        donnees.put("etat_precedent", etat.name());
        donnees.put("motif", motif);
        evenements.publier(TypeEvenement.ReservationExpiree, donnees,
                reservation.correlationId());

        louages.recalculerEtat(reservation.louageId(), "expiration_reservation", null);
    }

    /** Libère les places des réservations dont le délai est dépassé. */
    @Transactional
    public List<String> balayerExpirations() {
        List<String> expirees = new ArrayList<>();
        for (LigneReservation reservation : depot.reservationsAExpirer(horloge.iso())) {
            expirer(reservation);
            expirees.add(reservation.code());
        }
        return expirees;
    }
}
