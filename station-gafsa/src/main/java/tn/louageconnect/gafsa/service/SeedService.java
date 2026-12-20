package tn.louageconnect.gafsa.service;

import java.time.OffsetDateTime;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import tn.louageconnect.gafsa.config.ParametresStation;
import tn.louageconnect.gafsa.domain.Horloge;
import tn.louageconnect.gafsa.repository.StationRepository;

/**
 * Données initiales de la station de Gafsa.
 *
 * <p>Référentiel réaliste puis historique de fréquentation reconstitué jour par
 * jour. L'historique est généré par accumulation réelle des arrivées (un départ
 * a lieu quand le véhicule est rempli), ce qui rend les durées de remplissage
 * cohérentes avec les taux d'arrivée. La graine aléatoire est fixe : la
 * génération est reproductible.</p>
 *
 * <p>Le réseau est volontairement construit pour qu'il n'existe aucun trajet
 * direct Gafsa -&gt; Gabès : une correspondance via Sfax est nécessaire, ce qui
 * exerce réellement la composition de services de LouageConnect.</p>
 */
@Service
public class SeedService {

    private static final Logger JOURNAL = LoggerFactory.getLogger(SeedService.class);
    private static final long GRAINE = 20260401L;
    private static final int JOURS_HISTORIQUE = 14;
    private static final int CAPACITE_REFERENCE = 8;

    private static final String[][] CHAUFFEURS = {
            {"Slim Abdelli", "+216 98 334 001", "GFS-P-20011"},
            {"Mounir Khalfaoui", "+216 97 221 455", "GFS-P-20012"},
            {"Fethi Amri", "+216 95 667 820", "GFS-P-20013"},
            {"Lotfi Sassi", "+216 92 118 309", "GFS-P-20014"},
            {"Ridha Ben Salah", "+216 94 552 740", "GFS-P-20015"},
            {"Walid Ayari", "+216 99 806 133", "GFS-P-20016"},
            {"Khaled Nasri", "+216 96 473 288", "GFS-P-20017"},
            {"Imed Gharbi", "+216 93 910 642", "GFS-P-20018"},
    };

    private static final Object[][] VEHICULES = {
            {"121 TU 3301", "Mercedes Vito", 8},
            {"121 TU 8842", "Toyota Hiace", 8},
            {"122 TU 1507", "Renault Trafic", 8},
            {"122 TU 6693", "Mercedes Vito", 8},
            {"123 TU 4418", "Toyota Hiace", 8},
            {"123 TU 9025", "Fiat Ducato", 8},
            {"124 TU 7136", "Mercedes Vito", 8},
            {"124 TU 2580", "Renault Trafic", 8},
            {"125 TU 5064", "Toyota Hiace", 8},
            {"125 TU 8371", "Mercedes Vito", 8},
    };

    /** ville, distance_km, duree_minutes, tarif_dt, taux d'arrivée de référence (voyageurs/h) */
    private static final Object[][] DESTINATIONS = {
            {"Sfax", 180.0, 150, 15.0, 7.0},
            {"Tunis", 350.0, 270, 28.0, 6.0},
            {"Tozeur", 90.0, 80, 8.0, 4.0},
            {"Kairouan", 200.0, 165, 17.0, 3.0},
            {"Sidi Bouzid", 95.0, 80, 8.5, 5.0},
    };

    private static final Map<Integer, Double> PROFIL_HORAIRE = new LinkedHashMap<>();
    static {
        PROFIL_HORAIRE.put(6, 0.6); PROFIL_HORAIRE.put(7, 1.4); PROFIL_HORAIRE.put(8, 1.5);
        PROFIL_HORAIRE.put(9, 1.1); PROFIL_HORAIRE.put(10, 0.8); PROFIL_HORAIRE.put(11, 0.8);
        PROFIL_HORAIRE.put(12, 0.7); PROFIL_HORAIRE.put(13, 0.8); PROFIL_HORAIRE.put(14, 0.9);
        PROFIL_HORAIRE.put(15, 1.0); PROFIL_HORAIRE.put(16, 1.3); PROFIL_HORAIRE.put(17, 1.4);
        PROFIL_HORAIRE.put(18, 1.0); PROFIL_HORAIRE.put(19, 0.6); PROFIL_HORAIRE.put(20, 0.3);
    }

    private final StationRepository depot;
    private final ParametresStation parametres;
    private final Horloge horloge;
    private final SecuriteService securite;
    private final LouageService louages;

    public SeedService(StationRepository depot, ParametresStation parametres, Horloge horloge,
                       SecuriteService securite, LouageService louages) {
        this.depot = depot;
        this.parametres = parametres;
        this.horloge = horloge;
        this.securite = securite;
        this.louages = louages;
    }

    @EventListener(ApplicationReadyEvent.class)
    public void initialisationAuDemarrage() {
        Map<String, Object> resultat = initialiser(false);
        JOURNAL.info("Données de la station : {}", resultat.get("statut"));
    }

    public boolean donneesPresentes() {
        return depot.compter("SELECT COUNT(*) FROM destinations") > 0;
    }

    @Transactional
    public Map<String, Object> initialiser(boolean forcer) {
        if (donneesPresentes() && !forcer) {
            return Map.of("statut", "deja_initialisee");
        }
        Random aleatoire = new Random(GRAINE);

        for (String[] chauffeur : CHAUFFEURS) {
            depot.jdbc().update("""
                    INSERT OR IGNORE INTO chauffeurs (nom, telephone, numero_permis)
                    VALUES (?,?,?)
                    """, chauffeur[0], chauffeur[1], chauffeur[2]);
        }
        List<Long> idsChauffeurs = depot.jdbc().queryForList(
                "SELECT id FROM chauffeurs ORDER BY id", Long.class);
        for (int index = 0; index < VEHICULES.length; index++) {
            Object[] vehicule = VEHICULES[index];
            depot.jdbc().update("""
                    INSERT OR IGNORE INTO vehicules (immatriculation, modele, capacite, chauffeur_id)
                    VALUES (?,?,?,?)
                    """, vehicule[0], vehicule[1], vehicule[2],
                    idsChauffeurs.get(index % idsChauffeurs.size()));
        }
        for (Object[] destination : DESTINATIONS) {
            depot.jdbc().update("""
                    INSERT OR IGNORE INTO destinations (ville, distance_km, duree_minutes, tarif_dt)
                    VALUES (?,?,?,?)
                    """, destination[0], destination[1], destination[2], destination[3]);
        }

        depot.jdbc().update("""
                INSERT OR IGNORE INTO utilisateurs (identifiant, mot_de_passe_hash, nom_complet, role)
                VALUES (?,?,?,?)
                """, "agent.gafsa", securite.hacherMotDePasse(parametres.getMotDePasseAgent()),
                "Agent de la station de Gafsa", SecuriteService.ROLE_AGENT);
        depot.jdbc().update("""
                INSERT OR IGNORE INTO utilisateurs (identifiant, mot_de_passe_hash, nom_complet, role)
                VALUES (?,?,?,?)
                """, "admin.gafsa", securite.hacherMotDePasse(parametres.getCleAdmin()),
                "Administrateur technique", SecuriteService.ROLE_ADMIN);

        // --- historique de fréquentation ---------------------------------
        Map<String, Map<String, Object>> destinations = new LinkedHashMap<>();
        for (Map<String, Object> ligne : depot.destinations(false)) {
            destinations.put(String.valueOf(ligne.get("ville")), ligne);
        }
        List<Long> idsVehicules = depot.jdbc().queryForList(
                "SELECT id FROM vehicules ORDER BY id", Long.class);
        OffsetDateTime aujourdhui = horloge.maintenant().truncatedTo(ChronoUnit.DAYS);
        int nbArrivees = 0;
        int nbDeparts = 0;

        for (Object[] definition : DESTINATIONS) {
            Map<String, Object> destination = destinations.get(String.valueOf(definition[0]));
            int destinationId = ((Number) destination.get("id")).intValue();
            int dureeTrajet = ((Number) destination.get("duree_minutes")).intValue();
            double tauxReference = (Double) definition[4];

            for (int jour = JOURS_HISTORIQUE; jour >= 1; jour--) {
                OffsetDateTime date = aujourdhui.minusDays(jour);
                int accumulateur = 0;
                OffsetDateTime debutRemplissage = date.plusHours(6);
                for (Map.Entry<Integer, Double> creneau : PROFIL_HORAIRE.entrySet()) {
                    double attendu = tauxReference * creneau.getValue();
                    int nombre = Math.max(0, (int) Math.round(
                            attendu + aleatoire.nextGaussian() * attendu * 0.35));
                    List<Integer> minutes = minutesAleatoires(aleatoire, nombre);
                    for (int minute : minutes) {
                        OffsetDateTime moment = date.plusHours(creneau.getKey()).plusMinutes(minute);
                        depot.jdbc().update("""
                                INSERT INTO arrivees_voyageurs
                                    (destination_id, nb_places, arrive_le, jour_semaine,
                                     creneau_heure, origine)
                                VALUES (?,1,?,?,?,'HISTORIQUE_INITIAL')
                                """, destinationId, horloge.iso(moment),
                                moment.getDayOfWeek().getValue() - 1, moment.getHour());
                        nbArrivees++;
                        accumulateur++;
                        if (accumulateur >= CAPACITE_REFERENCE) {
                            accumulateur -= CAPACITE_REFERENCE;
                            long vehiculeId = idsVehicules.get(
                                    aleatoire.nextInt(idsVehicules.size()));
                            double dureeRemplissage = Math.max(1.0,
                                    Math.round(ChronoUnit.SECONDS.between(debutRemplissage, moment)
                                            / 0.6) / 100.0);
                            depot.jdbc().update("""
                                    INSERT INTO historique_departs
                                        (destination_id, vehicule_id, louage_id, depart_le,
                                         arrivee_le, duree_remplissage_minutes, nb_passagers,
                                         capacite, jour_semaine, creneau_heure, origine)
                                    VALUES (?,?,NULL,?,?,?,?,?,?,?,'HISTORIQUE_INITIAL')
                                    """, destinationId, vehiculeId, horloge.iso(moment),
                                    horloge.iso(moment.plusMinutes(dureeTrajet)), dureeRemplissage,
                                    CAPACITE_REFERENCE, CAPACITE_REFERENCE,
                                    moment.getDayOfWeek().getValue() - 1, moment.getHour());
                            nbDeparts++;
                            debutRemplissage = moment;
                        }
                    }
                }
            }
        }

        // --- file d'attente initiale --------------------------------------
        List<Map<String, Object>> vehicules = depot.vehicules();
        List<Map<String, Object>> listeDestinations = depot.destinations(false);
        List<Long> louagesCrees = new ArrayList<>();
        for (int index = 0; index < vehicules.size(); index++) {
            int vehiculeId = ((Number) vehicules.get(index).get("id")).intValue();
            int destinationId = ((Number) listeDestinations
                    .get(index % listeDestinations.size()).get("id")).intValue();
            try {
                louagesCrees.add(louages.creerLouage(vehiculeId, destinationId).id());
            } catch (RuntimeException exception) {
                JOURNAL.debug("Véhicule {} non mis en file : {}", vehiculeId,
                        exception.getMessage());
            }
        }

        // Quelques voyageurs physiques déjà présents, pour un état initial réaliste.
        Map<String, Integer> presences = Map.of(
                "Sfax", 3, "Tunis", 2, "Tozeur", 1, "Kairouan", 0, "Sidi Bouzid", 2);
        String[] noms = {"Hedi M.", "Nour B.", "Sofien R.", "Leila T.", "Bilel K.", "Asma G."};
        for (Long louageId : louagesCrees) {
            depot.louage(louageId).ifPresent(louage -> {
                if (!"EN_REMPLISSAGE".equals(louage.etat())) {
                    return;
                }
                int nombre = presences.getOrDefault(louage.destination(), 0);
                for (int i = 0; i < nombre; i++) {
                    louages.enregistrerPassagerPhysique(
                            String.valueOf(louage.id()), noms[i % noms.length], 1);
                }
            });
        }

        Map<String, Object> resultat = new LinkedHashMap<>();
        resultat.put("statut", "initialisee");
        resultat.put("chauffeurs", CHAUFFEURS.length);
        resultat.put("vehicules", VEHICULES.length);
        resultat.put("destinations", DESTINATIONS.length);
        resultat.put("arriveesHistoriques", nbArrivees);
        resultat.put("departsHistoriques", nbDeparts);
        resultat.put("louagesEnFile", louagesCrees.size());
        return resultat;
    }

    private static List<Integer> minutesAleatoires(Random aleatoire, int nombre) {
        List<Integer> toutes = new ArrayList<>();
        for (int minute = 0; minute < 60; minute++) {
            toutes.add(minute);
        }
        List<Integer> choisies = new ArrayList<>();
        int aPrendre = Math.min(nombre, 60);
        for (int i = 0; i < aPrendre; i++) {
            choisies.add(toutes.remove(aleatoire.nextInt(toutes.size())));
        }
        choisies.sort(Integer::compareTo);
        return choisies;
    }

    /** Réinitialisation complète (opération d'administration protégée). */
    @Transactional
    public Map<String, Object> reinitialiser() {
        for (String table : List.of("journal_transitions", "evenements", "arrivees_voyageurs",
                "historique_departs", "passagers", "reservations", "louages", "vehicules",
                "destinations", "chauffeurs", "utilisateurs")) {
            depot.jdbc().update("DELETE FROM " + table);
        }
        depot.jdbc().update("DELETE FROM sqlite_sequence");
        return initialiser(true);
    }
}
