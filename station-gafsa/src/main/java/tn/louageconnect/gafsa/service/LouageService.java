package tn.louageconnect.gafsa.service;

import java.time.Duration;
import java.time.OffsetDateTime;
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
 * Cycle de vie des louages, files d'attente et comptabilité des places.
 *
 * <p>Comptabilité d'un louage (invariant garanti aussi par la base) :</p>
 * <pre>
 * capacite = placesLibres
 *          + placesBloquees   (réservations TEMPORAIRE)
 *          + placesReservees  (réservations CONFIRMEE, voyageur attendu)
 *          + placesOccupees   (passagers physiquement présents)
 * </pre>
 *
 * <p>{@code placesOccupees} regroupe les voyageurs réellement présents :
 * passagers enregistrés au guichet et détenteurs d'une réservation ayant fait
 * leur check-in. Un véhicule COMPLET (toutes places attribuées) est donc
 * distinct d'un véhicule PRET_A_PARTIR (tous les passagers sont là).</p>
 */
@Service
public class LouageService {

    /** Résultat d'un départ confirmé. */
    public record ResultatDepart(
            LigneLouage louage,
            List<String> reservationsLiberees,
            Long louageSuivant,
            Double dureeRemplissageMinutes) {
    }

    private final StationRepository depot;
    private final ParametresStation parametres;
    private final Horloge horloge;
    private final EvenementService evenements;

    public LouageService(StationRepository depot, ParametresStation parametres,
                         Horloge horloge, EvenementService evenements) {
        this.depot = depot;
        this.parametres = parametres;
        this.horloge = horloge;
        this.evenements = evenements;
    }

    // ------------------------------------------------------------------ //
    // Identifiants globaux
    // ------------------------------------------------------------------ //
    public String idGlobal(long idLocal) {
        return parametres.getId() + ":" + idLocal;
    }

    /** Accepte « gafsa:12 » ou « 12 » et retourne 12. */
    public long idLocal(String identifiant) {
        if (identifiant == null || identifiant.isBlank()) {
            throw ErreurMetier.invalide("Identifiant de louage manquant.");
        }
        String texte = identifiant.trim();
        int separateur = texte.indexOf(':');
        if (separateur >= 0) {
            String prefixe = texte.substring(0, separateur);
            if (!prefixe.equalsIgnoreCase(parametres.getId())) {
                throw ErreurMetier.introuvable("L'identifiant « " + identifiant
                        + " » n'appartient pas à cette station.")
                        .avec("station_attendue", parametres.getId());
            }
            texte = texte.substring(separateur + 1);
        }
        try {
            return Long.parseLong(texte);
        } catch (NumberFormatException exception) {
            throw ErreurMetier.introuvable(
                    "Identifiant de louage invalide : « " + identifiant + " ».");
        }
    }

    public LigneLouage obtenirLouage(String identifiant) {
        long id = idLocal(identifiant);
        return depot.louage(id).orElseThrow(() ->
                ErreurMetier.introuvable("Louage « " + identifiant + " » introuvable."));
    }

    // ------------------------------------------------------------------ //
    // Places et états
    // ------------------------------------------------------------------ //
    public int quotaEnLigneMax(int capacite) {
        return (int) Math.floor(capacite * parametres.getRegles().getQuotaReservationEnLigne());
    }

    public int quotaEnLigneRestant(long louageId, int capacite) {
        return Math.max(0, quotaEnLigneMax(capacite) - depot.placesEnLigneAttribuees(louageId));
    }

    /** État déduit du remplissage courant, pour un louage en cours de remplissage. */
    public EtatLouage etatCible(LigneLouage louage) {
        EtatLouage etat = louage.etatEnum();
        if (!EtatLouage.EN_COURS_DE_REMPLISSAGE.contains(etat)) {
            return etat;
        }
        if (louage.placesOccupees() >= louage.capacite()) {
            return EtatLouage.PRET_A_PARTIR;
        }
        int libres = louage.placesLibres();
        if (libres == 0) {
            return EtatLouage.COMPLET;
        }
        if (libres <= parametres.getRegles().getSeuilPresqueComplet()) {
            return EtatLouage.PRESQUE_COMPLET;
        }
        return EtatLouage.EN_REMPLISSAGE;
    }

    /** Applique une transition d'état après avoir vérifié qu'elle est autorisée. */
    public void appliquerTransition(LigneLouage louage, EtatLouage cible,
                                    String motif, String correlationId) {
        EtatLouage avant = louage.etatEnum();
        if (avant == cible) {
            return;
        }
        if (!avant.peutAllerVers(cible)) {
            throw new ErreurMetier("TRANSITION_INTERDITE",
                    "Transition " + avant + " -> " + cible + " non autorisée.")
                    .avec("etat_actuel", avant).avec("etat_demande", cible);
        }
        depot.majEtat(louage.id(), cible.name());
        depot.journaliserTransition(louage.id(), avant.name(), cible.name(), motif, horloge.iso());
        TypeEvenement type = TypeEvenement.pourEtat(cible);
        if (type != null) {
            Map<String, Object> donnees = new LinkedHashMap<>();
            donnees.put("louage_id", idGlobal(louage.id()));
            donnees.put("destination", louage.destination());
            donnees.put("etat", cible.name());
            donnees.put("etat_precedent", avant.name());
            donnees.put("places_libres", louage.placesLibres());
            donnees.put("places_occupees", louage.placesOccupees());
            donnees.put("capacite", louage.capacite());
            donnees.put("motif", motif);
            evenements.publier(type, donnees, correlationId);
        }
    }

    /** Relit le louage et ajuste son état d'après le remplissage courant. */
    public LigneLouage recalculerEtat(long louageId, String motif, String correlationId) {
        LigneLouage louage = depot.louage(louageId).orElseThrow(() ->
                ErreurMetier.introuvable("Louage " + idGlobal(louageId) + " introuvable."));
        EtatLouage cible = etatCible(louage);
        if (cible != louage.etatEnum()) {
            appliquerTransition(louage, cible, motif, correlationId);
            louage = depot.louage(louageId).orElseThrow();
        }
        return louage;
    }

    /**
     * Met le premier véhicule en attente en remplissage si la place est libre.
     *
     * <p>L'ordre de passage de la file est strictement respecté : un seul
     * louage est en remplissage par destination à la fois.</p>
     */
    public Long activerFile(int destinationId) {
        if (depot.louageEnRemplissage(destinationId).isPresent()) {
            return null;
        }
        Optional<Long> suivant = depot.prochainEnAttente(destinationId);
        if (suivant.isEmpty()) {
            return null;
        }
        long id = suivant.get();
        depot.jdbc().update("UPDATE louages SET etat = ?, remplissage_debut_le = ? WHERE id = ?",
                EtatLouage.EN_REMPLISSAGE.name(), horloge.iso(), id);
        depot.journaliserTransition(id, EtatLouage.EN_ATTENTE.name(),
                EtatLouage.EN_REMPLISSAGE.name(), "tete_de_file", horloge.iso());
        return id;
    }

    // ------------------------------------------------------------------ //
    // Opérations métier
    // ------------------------------------------------------------------ //
    @Transactional
    public LigneLouage creerLouage(int vehiculeId, int destinationId) {
        Map<String, Object> vehicule = depot.vehiculeParId(vehiculeId).orElseThrow(() ->
                ErreurMetier.introuvable("Véhicule " + vehiculeId + " introuvable."));
        if (!estVrai(vehicule.get("actif"))) {
            throw new ErreurMetier("VEHICULE_INACTIF",
                    "Le véhicule " + vehicule.get("immatriculation") + " est inactif.");
        }
        Map<String, Object> destination = depot.destinationParId(destinationId).orElseThrow(() ->
                ErreurMetier.introuvable("Destination " + destinationId + " introuvable."));
        if (!estVrai(destination.get("actif"))) {
            throw new ErreurMetier("DESTINATION_INACTIVE",
                    "La destination " + destination.get("ville") + " est inactive.");
        }
        depot.louageActifDuVehicule(vehiculeId).ifPresent(existant -> {
            throw new ErreurMetier("VEHICULE_DEJA_EN_FILE",
                    "Le véhicule " + vehicule.get("immatriculation")
                            + " est déjà dans une file d'attente.")
                    .avec("louage_id", idGlobal(existant));
        });

        int position = depot.positionFileMax(destinationId) + 1;
        int capacite = ((Number) vehicule.get("capacite")).intValue();
        depot.jdbc().update("""
                INSERT INTO louages (vehicule_id, destination_id, etat, position_file,
                                     capacite, cree_le)
                VALUES (?,?,?,?,?,?)
                """, vehiculeId, destinationId, EtatLouage.EN_ATTENTE.name(), position,
                capacite, horloge.iso());
        Long louageId = depot.jdbc().queryForObject("SELECT last_insert_rowid()", Long.class);
        depot.journaliserTransition(louageId, null, EtatLouage.EN_ATTENTE.name(),
                "mise_en_file", horloge.iso());
        activerFile(destinationId);
        return depot.louage(louageId).orElseThrow();
    }

    /**
     * Enregistre un voyageur présent physiquement à la station (guichet).
     *
     * <p>Les voyageurs physiques et les voyageurs en ligne consomment le même
     * inventaire de places.</p>
     */
    @Transactional
    public Map<String, Object> enregistrerPassagerPhysique(String identifiant, String nom,
                                                            int nbPlaces) {
        long louageId = idLocal(identifiant);
        LigneLouage louage = depot.louage(louageId).orElseThrow(() ->
                ErreurMetier.introuvable("Louage « " + identifiant + " » introuvable."));
        EtatLouage etat = louage.etatEnum();
        if (!EtatLouage.RESERVABLES.contains(etat)) {
            throw new ErreurMetier("LOUAGE_NON_RESERVABLE",
                    "Le louage est dans l'état " + etat
                            + " : il n'accepte pas de nouveau passager.")
                    .avec("etat", etat);
        }
        int libres = louage.placesLibres();
        if (nbPlaces > libres) {
            throw new ErreurMetier("CAPACITE_DEPASSEE",
                    nbPlaces + " place(s) demandée(s) pour " + libres + " place(s) libre(s).")
                    .avec("places_libres", libres);
        }
        depot.ajusterPlaces(louageId, "places_occupees", nbPlaces);
        String horodatage = horloge.iso();
        depot.jdbc().update("""
                INSERT INTO passagers (louage_id, nom, nb_places, origine, enregistre_le)
                VALUES (?,?,?,'PHYSIQUE',?)
                """, louageId, nom.trim(), nbPlaces, horodatage);
        Long passagerId = depot.jdbc().queryForObject("SELECT last_insert_rowid()", Long.class);
        depot.jdbc().update("""
                INSERT INTO arrivees_voyageurs
                    (destination_id, nb_places, arrive_le, jour_semaine, creneau_heure, origine)
                VALUES (?,?,?,?,?,'REEL')
                """, louage.destinationId(), nbPlaces, horodatage,
                horloge.jourSemaine(), horloge.creneauHoraire());

        Map<String, Object> donnees = new LinkedHashMap<>();
        donnees.put("louage_id", idGlobal(louageId));
        donnees.put("destination", louage.destination());
        donnees.put("nb_places", nbPlaces);
        donnees.put("places_libres", libres - nbPlaces);
        evenements.publier(TypeEvenement.PassagerEnregistre, donnees, null);

        recalculerEtat(louageId, "enregistrement_passager_physique", null);

        Map<String, Object> passager = new LinkedHashMap<>();
        passager.put("id", passagerId);
        passager.put("louage_id", idGlobal(louageId));
        passager.put("nom", nom.trim());
        passager.put("nb_places", nbPlaces);
        passager.put("origine", "PHYSIQUE");
        passager.put("enregistre_le", horodatage);
        return passager;
    }

    /**
     * Confirme le départ d'un louage (décision de l'agent de station).
     *
     * <p>Départ normal : tous les passagers attribués sont physiquement présents.
     * Départ forcé : l'agent décide de partir alors que des voyageurs attendus
     * sont absents, à condition que le taux d'occupation minimal configuré soit
     * atteint. Les réservations non honorées passent alors en EXPIREE et leurs
     * places sont libérées.</p>
     */
    @Transactional
    public ResultatDepart confirmerDepart(String identifiant, boolean force, String motif) {
        long louageId = idLocal(identifiant);
        LigneLouage louage = depot.louage(louageId).orElseThrow(() ->
                ErreurMetier.introuvable("Louage « " + identifiant + " » introuvable."));
        EtatLouage etat = louage.etatEnum();
        if (etat == EtatLouage.EN_TRAJET || etat == EtatLouage.ARRIVE) {
            throw new ErreurMetier("LOUAGE_DEJA_PARTI",
                    "Le louage est déjà dans l'état " + etat + ".").avec("etat", etat);
        }
        int capacite = louage.capacite();
        int occupees = louage.placesOccupees();
        int minimum = Math.max(1, (int) Math.ceil(
                capacite * parametres.getRegles().getOccupationMinDepartForce()));

        if (etat != EtatLouage.PRET_A_PARTIR) {
            if (!force) {
                throw new ErreurMetier("DEPART_IMPOSSIBLE",
                        "Le louage n'est pas prêt à partir : " + occupees + "/" + capacite
                                + " passagers présents. Utilisez un départ forcé si la règle "
                                + "métier le permet.")
                        .avec("places_occupees", occupees).avec("capacite", capacite)
                        .avec("minimum_depart_force", minimum).avec("etat", etat);
            }
            if (occupees < minimum) {
                throw new ErreurMetier("DEPART_IMPOSSIBLE",
                        "Départ forcé refusé : " + occupees + " passagers présents, minimum "
                                + "requis " + minimum + ".")
                        .avec("places_occupees", occupees)
                        .avec("minimum_depart_force", minimum);
            }
        }

        // Libération des réservations non honorées.
        List<String> liberees = new ArrayList<>();
        for (LigneReservation reservation : depot.reservationsDuLouageDansEtats(
                louageId, List.of(EtatReservation.TEMPORAIRE.name(),
                        EtatReservation.CONFIRMEE.name()))) {
            String colonne = reservation.etatEnum().colonnePlaces();
            depot.ajusterPlaces(louageId, colonne, -reservation.nbPlaces());
            depot.jdbc().update("""
                    UPDATE reservations SET etat = ?, cloture_le = ?, motif = ? WHERE id = ?
                    """, EtatReservation.EXPIREE.name(), horloge.iso(),
                    "voyageur absent au départ du véhicule", reservation.id());
            Map<String, Object> donnees = new LinkedHashMap<>();
            donnees.put("code", reservation.code());
            donnees.put("louage_id", idGlobal(louageId));
            donnees.put("motif", "absent_au_depart");
            donnees.put("nb_places", reservation.nbPlaces());
            evenements.publier(TypeEvenement.ReservationExpiree, donnees,
                    reservation.correlationId());
            liberees.add(reservation.code());
        }

        // Les voyageurs présents consomment effectivement leur place.
        depot.jdbc().update("""
                UPDATE reservations SET etat = ?, cloture_le = ?
                WHERE louage_id = ? AND etat = ?
                """, EtatReservation.UTILISEE.name(), horloge.iso(), louageId,
                EtatReservation.CHECK_IN_EFFECTUE.name());

        louage = depot.louage(louageId).orElseThrow();
        String departIso = horloge.iso();
        OffsetDateTime debut = Horloge.depuisIso(louage.remplissageDebutLe());
        Double dureeRemplissage = debut == null ? null
                : Math.round(Duration.between(debut, horloge.maintenant()).toMillis() / 600.0)
                  / 100.0;

        depot.jdbc().update("UPDATE louages SET depart_le = ? WHERE id = ?", departIso, louageId);
        appliquerTransition(louage, EtatLouage.EN_TRAJET,
                motif != null ? motif : (force ? "depart_force" : "depart_normal"), null);

        depot.jdbc().update("""
                INSERT INTO historique_departs
                    (destination_id, vehicule_id, louage_id, depart_le,
                     duree_remplissage_minutes, nb_passagers, capacite,
                     jour_semaine, creneau_heure, origine)
                VALUES (?,?,?,?,?,?,?,?,?,'REEL')
                """, louage.destinationId(), louage.vehiculeId(), louageId, departIso,
                dureeRemplissage, louage.placesOccupees(), louage.capacite(),
                horloge.jourSemaine(), horloge.creneauHoraire());

        Long suivant = activerFile(louage.destinationId());
        return new ResultatDepart(depot.louage(louageId).orElseThrow(), liberees, suivant,
                dureeRemplissage);
    }

    @Transactional
    public LigneLouage confirmerArrivee(String identifiant, String motif) {
        long louageId = idLocal(identifiant);
        LigneLouage louage = depot.louage(louageId).orElseThrow(() ->
                ErreurMetier.introuvable("Louage « " + identifiant + " » introuvable."));
        if (louage.etatEnum() != EtatLouage.EN_TRAJET) {
            throw new ErreurMetier("TRANSITION_INTERDITE",
                    "Seul un louage EN_TRAJET peut arriver (état actuel : "
                            + louage.etat() + ").").avec("etat", louage.etat());
        }
        String arriveeIso = horloge.iso();
        depot.jdbc().update("UPDATE louages SET arrivee_le = ? WHERE id = ?", arriveeIso, louageId);
        depot.jdbc().update("UPDATE historique_departs SET arrivee_le = ? WHERE louage_id = ?",
                arriveeIso, louageId);
        appliquerTransition(louage, EtatLouage.ARRIVE,
                motif != null ? motif : "arrivee_confirmee", null);
        return depot.louage(louageId).orElseThrow();
    }

    @Transactional
    public LigneLouage declarerIndisponible(String identifiant, String motif) {
        long louageId = idLocal(identifiant);
        LigneLouage louage = depot.louage(louageId).orElseThrow(() ->
                ErreurMetier.introuvable("Louage « " + identifiant + " » introuvable."));
        for (LigneReservation reservation : depot.reservationsDuLouageDansEtats(
                louageId, List.of(EtatReservation.TEMPORAIRE.name(),
                        EtatReservation.CONFIRMEE.name(),
                        EtatReservation.CHECK_IN_EFFECTUE.name()))) {
            depot.jdbc().update("""
                    UPDATE reservations SET etat = ?, cloture_le = ?, motif = ? WHERE id = ?
                    """, EtatReservation.ANNULEE.name(), horloge.iso(),
                    "véhicule indisponible : " + motif, reservation.id());
            Map<String, Object> donnees = new LinkedHashMap<>();
            donnees.put("code", reservation.code());
            donnees.put("louage_id", idGlobal(louageId));
            donnees.put("motif", "vehicule_indisponible");
            evenements.publier(TypeEvenement.ReservationAnnulee, donnees,
                    reservation.correlationId());
        }
        depot.jdbc().update("""
                UPDATE louages SET places_bloquees = 0, places_reservees = 0,
                       places_occupees = 0 WHERE id = ?
                """, louageId);
        appliquerTransition(louage, EtatLouage.INDISPONIBLE, motif, null);
        activerFile(louage.destinationId());
        return depot.louage(louageId).orElseThrow();
    }

    private static boolean estVrai(Object valeur) {
        if (valeur instanceof Boolean booleen) {
            return booleen;
        }
        return valeur instanceof Number nombre && nombre.intValue() != 0;
    }
}
