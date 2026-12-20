package tn.louageconnect.gafsa.service;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import org.springframework.stereotype.Service;

import tn.louageconnect.gafsa.config.ParametresStation;
import tn.louageconnect.gafsa.domain.EtatLouage;
import tn.louageconnect.gafsa.domain.Horloge;
import tn.louageconnect.gafsa.domain.LigneLouage;
import tn.louageconnect.gafsa.repository.StationRepository;

/**
 * Estimation statistique du temps d'attente et statistiques de fréquentation.
 *
 * <p>Méthode déterministe et explicable, sans apprentissage automatique :</p>
 * <pre>
 * places manquantes = capacité - passagers physiquement présents
 * besoin physique   = places manquantes - places déjà attribuées à des
 *                     voyageurs attendus (bloquées + réservées)
 * temps estimé      = besoin physique / taux moyen d'arrivée
 * </pre>
 *
 * <p>Le taux moyen d'arrivée provient de l'historique réel des arrivées de
 * voyageurs de la station, pour la même destination et le même créneau
 * horaire. L'intervalle provient de l'écart-type observé des arrivées par
 * journée. Lorsque les observations sont insuffisantes ou que le taux est nul,
 * aucune estimation n'est produite.</p>
 */
@Service
public class StatistiqueService {

    public static final String QUALITE_SUFFISANTE = "SUFFISANTE";
    public static final String QUALITE_FAIBLE = "FAIBLE";
    public static final String QUALITE_INSUFFISANTE = "INSUFFISANTE";
    private static final int OBSERVATIONS_SUFFISANTES = 5;
    private static final int OBSERVATIONS_MINIMALES = 2;

    /** Taux d'arrivée mesuré et sa variabilité. */
    public record TauxArrivee(double tauxParHeure, double ecartTypeParHeure,
                              int observations, String methode, Integer creneau) {
    }

    /** Estimation d'attente publiée (champs nuls = aucune estimation). */
    public record Estimation(String louageId, String destination, int placesManquantes,
                             Double tauxArriveeParHeure, Double minutesEstimees,
                             Double minutesMin, Double minutesMax, String qualite,
                             String methode, int observations, String explication) {
    }

    private final StationRepository depot;
    private final ParametresStation parametres;
    private final Horloge horloge;
    private final LouageService louages;

    public StatistiqueService(StationRepository depot, ParametresStation parametres,
                              Horloge horloge, LouageService louages) {
        this.depot = depot;
        this.parametres = parametres;
        this.horloge = horloge;
        this.louages = louages;
    }

    // ------------------------------------------------------------------ //
    // Taux d'arrivée
    // ------------------------------------------------------------------ //
    private Map<String, Integer> arriveesParJournee(int destinationId, Integer creneau,
                                                    Integer jour) {
        Map<String, Integer> parJour = new HashMap<>();
        for (Map<String, Object> ligne : depot.arriveesVoyageurs(destinationId, creneau, jour)) {
            String arriveLe = String.valueOf(ligne.get("arrive_le"));
            String journee = arriveLe.length() >= 10 ? arriveLe.substring(0, 10) : arriveLe;
            int places = ((Number) ligne.get("nb_places")).intValue();
            parJour.merge(journee, places, Integer::sum);
        }
        return parJour;
    }

    public TauxArrivee tauxArrivee(int destinationId, Integer creneauDemande) {
        int creneau = creneauDemande != null ? creneauDemande : horloge.creneauHoraire();
        int jour = horloge.jourSemaine();

        record Tentative(String methode, Integer creneau, Integer jour) {
        }
        List<Tentative> tentatives = List.of(
                new Tentative("destination + créneau horaire + jour de la semaine", creneau, jour),
                new Tentative("destination + créneau horaire", creneau, null),
                new Tentative("destination, tous créneaux confondus", null, null));

        for (Tentative tentative : tentatives) {
            Map<String, Integer> parJour =
                    arriveesParJournee(destinationId, tentative.creneau(), tentative.jour());
            if (parJour.size() >= OBSERVATIONS_MINIMALES) {
                List<Integer> valeurs = new ArrayList<>(parJour.values());
                double heuresParObservation = tentative.creneau() != null ? 1.0 : 24.0;
                double moyenne = valeurs.stream().mapToInt(Integer::intValue).average().orElse(0)
                        / heuresParObservation;
                double ecart = ecartType(valeurs) / heuresParObservation;
                return new TauxArrivee(arrondi(moyenne, 3), arrondi(ecart, 3), valeurs.size(),
                        tentative.methode(), tentative.creneau());
            }
        }
        int observations = arriveesParJournee(destinationId, null, null).size();
        return new TauxArrivee(0.0, 0.0, observations, "historique insuffisant", creneau);
    }

    private static double ecartType(List<Integer> valeurs) {
        if (valeurs.size() < 2) {
            return 0.0;
        }
        double moyenne = valeurs.stream().mapToInt(Integer::intValue).average().orElse(0);
        double somme = valeurs.stream()
                .mapToDouble(valeur -> Math.pow(valeur - moyenne, 2)).sum();
        return Math.sqrt(somme / (valeurs.size() - 1));
    }

    private static double arrondi(double valeur, int decimales) {
        double facteur = Math.pow(10, decimales);
        return Math.round(valeur * facteur) / facteur;
    }

    // ------------------------------------------------------------------ //
    // Estimation d'attente
    // ------------------------------------------------------------------ //
    public Estimation estimerAttente(String identifiant) {
        LigneLouage louage = louages.obtenirLouage(identifiant);
        String louageId = louages.idGlobal(louage.id());
        int capacite = louage.capacite();
        int occupees = louage.placesOccupees();
        int reservees = louage.placesReservees();
        int bloquees = louage.placesBloquees();
        int manquantes = Math.max(0, capacite - occupees);
        EtatLouage etat = louage.etatEnum();

        if (etat == EtatLouage.EN_TRAJET || etat == EtatLouage.ARRIVE
                || etat == EtatLouage.INDISPONIBLE) {
            return new Estimation(louageId, louage.destination(), manquantes, null, null, null,
                    null, QUALITE_INSUFFISANTE, "sans objet", 0,
                    "Le louage est dans l'état " + etat
                            + " : aucune estimation d'attente n'est pertinente.");
        }
        if (etat == EtatLouage.PRET_A_PARTIR || occupees >= capacite) {
            return new Estimation(louageId, louage.destination(), manquantes, null, 0.0, 0.0, 0.0,
                    QUALITE_SUFFISANTE, "véhicule complet et embarqué", 0,
                    "Tous les passagers sont présents : le départ est à la main de l'agent "
                            + "de station.");
        }

        int besoinPhysique = Math.max(0, capacite - occupees - reservees - bloquees);
        TauxArrivee taux = tauxArrivee(louage.destinationId(), null);

        if (besoinPhysique == 0) {
            int attendus = reservees + bloquees;
            double delaiMax = arrondi(
                    parametres.getRegles().getDelaiPresentationSecondes() / 60.0, 1);
            return new Estimation(louageId, louage.destination(), manquantes,
                    taux.tauxParHeure() > 0 ? taux.tauxParHeure() : null,
                    null, 0.0, delaiMax, QUALITE_FAIBLE,
                    "attente bornée par le délai de présentation", taux.observations(),
                    attendus + " place(s) sont déjà attribuées à des voyageurs attendus. "
                            + "Le départ dépend de leur présentation (délai maximal "
                            + delaiMax + " min), pas de nouvelles arrivées : aucune durée "
                            + "moyenne n'est publiée.");
        }

        if (taux.tauxParHeure() <= 0 || taux.observations() < OBSERVATIONS_MINIMALES) {
            return new Estimation(louageId, louage.destination(), manquantes,
                    taux.tauxParHeure() > 0 ? taux.tauxParHeure() : null, null, null, null,
                    QUALITE_INSUFFISANTE, taux.methode(), taux.observations(),
                    "Historique d'arrivées insuffisant pour cette destination ("
                            + taux.observations() + " journée(s) observée(s), taux mesuré "
                            + taux.tauxParHeure() + "/h) : aucune estimation n'est publiée.");
        }

        double tauxMin = Math.max(0.0, taux.tauxParHeure() - taux.ecartTypeParHeure());
        double tauxMax = taux.tauxParHeure() + taux.ecartTypeParHeure();
        double minutes = besoinPhysique / taux.tauxParHeure() * 60.0;
        Double minutesMin = tauxMax > 0 ? arrondi(besoinPhysique / tauxMax * 60.0, 1) : null;
        Double minutesMax = tauxMin > 0 ? arrondi(besoinPhysique / tauxMin * 60.0, 1) : null;
        String qualite = taux.observations() >= OBSERVATIONS_SUFFISANTES
                ? QUALITE_SUFFISANTE : QUALITE_FAIBLE;
        return new Estimation(louageId, louage.destination(), manquantes,
                arrondi(taux.tauxParHeure(), 2), arrondi(minutes, 1), minutesMin, minutesMax,
                qualite, "places manquantes / taux d'arrivée (" + taux.methode() + ")",
                taux.observations(),
                "Il manque " + besoinPhysique + " voyageur(s) non encore attribué(s). "
                        + "Le taux d'arrivée mesuré est de " + arrondi(taux.tauxParHeure(), 2)
                        + " voyageur(s)/heure (écart-type "
                        + arrondi(taux.ecartTypeParHeure(), 2) + "), soit une attente estimée de "
                        + arrondi(minutes, 1) + " min. " + (reservees + bloquees)
                        + " place(s) sont par ailleurs attribuées à des voyageurs attendus.");
    }

    // ------------------------------------------------------------------ //
    // Ordre de départ / files d'attente
    // ------------------------------------------------------------------ //
    public List<Map<String, Object>> informationsDeparts(String destination) {
        List<Map<String, Object>> destinations = (destination == null || destination.isBlank())
                ? depot.destinations(true)
                : List.of(depot.destinationParVille(destination).orElseThrow());
        List<Map<String, Object>> sortie = new ArrayList<>();
        for (Map<String, Object> dest : destinations) {
            List<LigneLouage> file = depot.louages(String.valueOf(dest.get("ville")), null, true);
            List<Map<String, Object>> entrees = new ArrayList<>();
            int rang = 1;
            for (LigneLouage ligne : file) {
                Map<String, Object> entree = new LinkedHashMap<>();
                entree.put("rang", rang++);
                entree.put("louage_id", louages.idGlobal(ligne.id()));
                entree.put("immatriculation", ligne.immatriculation());
                entree.put("etat", ligne.etat());
                entree.put("places_libres", ligne.placesLibres());
                entree.put("places_occupees", ligne.placesOccupees());
                entree.put("capacite", ligne.capacite());
                entrees.add(entree);
            }
            Map<String, Object> bloc = new LinkedHashMap<>();
            bloc.put("destination", dest.get("ville"));
            bloc.put("ville_depart", parametres.getVille());
            bloc.put("tarif_dt", ((Number) dest.get("tarif_dt")).doubleValue());
            bloc.put("duree_minutes", ((Number) dest.get("duree_minutes")).intValue());
            bloc.put("file", entrees);
            sortie.add(bloc);
        }
        return sortie;
    }

    // ------------------------------------------------------------------ //
    // Statistiques de fréquentation (espace agent)
    // ------------------------------------------------------------------ //
    public Map<String, Object> statistiquesFrequentation() {
        List<Map<String, Object>> parDestination = depot.jdbc().queryForList("""
                SELECT d.ville AS destination, COUNT(*) AS departs,
                       AVG(h.nb_passagers * 1.0 / h.capacite) AS taux_occupation,
                       AVG(h.duree_remplissage_minutes) AS remplissage_moyen,
                       SUM(h.nb_passagers) AS voyageurs
                FROM historique_departs h
                JOIN destinations d ON d.id = h.destination_id
                GROUP BY d.ville ORDER BY departs DESC
                """);
        List<Map<String, Object>> parCreneau = depot.jdbc().queryForList("""
                SELECT creneau_heure, COUNT(*) AS departs, SUM(nb_passagers) AS voyageurs
                FROM historique_departs GROUP BY creneau_heure ORDER BY creneau_heure
                """);
        List<Map<String, Object>> reservations = depot.jdbc().queryForList(
                "SELECT etat, COUNT(*) AS n FROM reservations GROUP BY etat");
        Map<String, Object> total = depot.jdbc().queryForMap("""
                SELECT COUNT(*) AS departs, COALESCE(SUM(nb_passagers),0) AS voyageurs,
                       AVG(nb_passagers * 1.0 / capacite) AS taux_occupation,
                       AVG(duree_remplissage_minutes) AS remplissage_moyen
                FROM historique_departs
                """);

        Map<String, Object> totalSortie = new LinkedHashMap<>();
        totalSortie.put("departs", nombre(total.get("departs")).intValue());
        totalSortie.put("voyageurs", nombre(total.get("voyageurs")).intValue());
        totalSortie.put("taux_occupation_moyen",
                arrondi(nombre(total.get("taux_occupation")).doubleValue(), 3));
        totalSortie.put("duree_remplissage_moyenne_minutes",
                total.get("remplissage_moyen") == null ? null
                        : arrondi(nombre(total.get("remplissage_moyen")).doubleValue(), 1));

        List<Map<String, Object>> destinationsSortie = new ArrayList<>();
        for (Map<String, Object> ligne : parDestination) {
            Map<String, Object> bloc = new LinkedHashMap<>();
            bloc.put("destination", ligne.get("destination"));
            bloc.put("departs", nombre(ligne.get("departs")).intValue());
            bloc.put("voyageurs", nombre(ligne.get("voyageurs")).intValue());
            bloc.put("taux_occupation_moyen",
                    arrondi(nombre(ligne.get("taux_occupation")).doubleValue(), 3));
            bloc.put("duree_remplissage_moyenne_minutes",
                    ligne.get("remplissage_moyen") == null ? null
                            : arrondi(nombre(ligne.get("remplissage_moyen")).doubleValue(), 1));
            destinationsSortie.add(bloc);
        }

        List<Map<String, Object>> creneauxSortie = new ArrayList<>();
        for (Map<String, Object> ligne : parCreneau) {
            Map<String, Object> bloc = new LinkedHashMap<>();
            bloc.put("creneau_heure", nombre(ligne.get("creneau_heure")).intValue());
            bloc.put("departs", nombre(ligne.get("departs")).intValue());
            bloc.put("voyageurs", nombre(ligne.get("voyageurs")).intValue());
            creneauxSortie.add(bloc);
        }

        Map<String, Integer> parEtat = new LinkedHashMap<>();
        for (Map<String, Object> ligne : reservations) {
            parEtat.put(String.valueOf(ligne.get("etat")), nombre(ligne.get("n")).intValue());
        }

        Map<String, Object> sortie = new LinkedHashMap<>();
        sortie.put("station_id", parametres.getId());
        sortie.put("genere_le", horloge.iso());
        sortie.put("total", totalSortie);
        sortie.put("par_destination", destinationsSortie);
        sortie.put("par_creneau", creneauxSortie);
        sortie.put("reservations_par_etat", parEtat);
        return sortie;
    }

    public List<Map<String, Object>> tauxArriveeParDestination() {
        List<Map<String, Object>> sortie = new ArrayList<>();
        for (Map<String, Object> destination : depot.destinations(true)) {
            int id = ((Number) destination.get("id")).intValue();
            TauxArrivee taux = tauxArrivee(id, null);
            Map<String, Object> bloc = new LinkedHashMap<>();
            bloc.put("destination", destination.get("ville"));
            bloc.put("taux_par_heure", taux.tauxParHeure());
            bloc.put("ecart_type_par_heure", taux.ecartTypeParHeure());
            bloc.put("observations", taux.observations());
            bloc.put("methode", taux.methode());
            bloc.put("creneau", taux.creneau());
            sortie.add(bloc);
        }
        return sortie;
    }

    private static Number nombre(Object valeur) {
        return valeur instanceof Number n ? n : 0;
    }
}
