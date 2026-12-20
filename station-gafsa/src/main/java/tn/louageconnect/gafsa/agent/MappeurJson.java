package tn.louageconnect.gafsa.agent;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import org.springframework.stereotype.Component;

import tn.louageconnect.gafsa.config.ParametresStation;
import tn.louageconnect.gafsa.domain.EtatLouage;
import tn.louageconnect.gafsa.domain.LigneLouage;
import tn.louageconnect.gafsa.domain.LigneReservation;
import tn.louageconnect.gafsa.service.LouageService;
import tn.louageconnect.gafsa.service.StatistiqueService;

/**
 * Représentations JSON de la façade agent.
 *
 * <p>Le format est volontairement identique à celui de la station de Sfax, ce
 * qui permet à l'interface agent de réutiliser les mêmes composants pour les
 * deux stations sans dupliquer de code. C'est une convention de présentation :
 * les deux stations n'ont aucune dépendance de code commune.</p>
 */
@Component
public class MappeurJson {

    private final ParametresStation parametres;
    private final LouageService louages;

    public MappeurJson(ParametresStation parametres, LouageService louages) {
        this.parametres = parametres;
        this.louages = louages;
    }

    public Map<String, Object> disponibilite(LigneLouage ligne) {
        int restant = louages.quotaEnLigneRestant(ligne.id(), ligne.capacite());
        Map<String, Object> sortie = new LinkedHashMap<>();
        sortie.put("louage_id", louages.idGlobal(ligne.id()));
        sortie.put("places_capacite", ligne.capacite());
        sortie.put("places_libres", ligne.placesLibres());
        sortie.put("places_bloquees", ligne.placesBloquees());
        sortie.put("places_reservees", ligne.placesReservees());
        sortie.put("places_occupees", ligne.placesOccupees());
        sortie.put("quota_en_ligne_restant", restant);
        sortie.put("reservable", EtatLouage.RESERVABLES.contains(ligne.etatEnum())
                && ligne.placesLibres() > 0 && restant > 0);
        sortie.put("etat", ligne.etat());
        return sortie;
    }

    public Map<String, Object> louage(LigneLouage ligne) {
        Map<String, Object> sortie = new LinkedHashMap<>();
        sortie.put("id", louages.idGlobal(ligne.id()));
        sortie.put("station_id", parametres.getId());
        sortie.put("vehicule_id", ligne.vehiculeId());
        sortie.put("immatriculation", ligne.immatriculation());
        sortie.put("modele", ligne.modele());
        sortie.put("chauffeur_nom", ligne.chauffeurNom());
        sortie.put("destination", ligne.destination());
        sortie.put("ville_depart", parametres.getVille());
        sortie.put("etat", ligne.etat());
        sortie.put("position_file", ligne.positionFile());
        sortie.put("tarif_dt", ligne.tarifDt());
        sortie.put("duree_minutes", ligne.dureeMinutes());
        sortie.put("disponibilite", disponibilite(ligne));
        sortie.put("cree_le", ligne.creeLe());
        sortie.put("remplissage_debut_le", ligne.remplissageDebutLe());
        sortie.put("depart_le", ligne.departLe());
        sortie.put("arrivee_le", ligne.arriveeLe());
        return sortie;
    }

    public List<Map<String, Object>> louages(List<LigneLouage> lignes) {
        List<Map<String, Object>> sortie = new ArrayList<>();
        for (LigneLouage ligne : lignes) {
            sortie.add(louage(ligne));
        }
        return sortie;
    }

    public Map<String, Object> reservation(LigneReservation ligne) {
        Map<String, Object> sortie = new LinkedHashMap<>();
        sortie.put("code", ligne.code());
        sortie.put("station_id", parametres.getId());
        sortie.put("louage_id", louages.idGlobal(ligne.louageId()));
        sortie.put("destination", ligne.destination());
        sortie.put("ville_depart", parametres.getVille());
        sortie.put("nom_passager", ligne.nomPassager());
        sortie.put("nb_places", ligne.nbPlaces());
        sortie.put("etat", ligne.etat());
        sortie.put("source", ligne.source());
        sortie.put("tarif_total_dt", ligne.tarifTotal());
        sortie.put("cree_le", ligne.creeLe());
        sortie.put("expire_le", ligne.expireLe());
        sortie.put("confirme_le", ligne.confirmeLe());
        sortie.put("checkin_le", ligne.checkinLe());
        sortie.put("cloture_le", ligne.clotureLe());
        sortie.put("motif", ligne.motif());
        sortie.put("correlation_id", ligne.correlationId());
        return sortie;
    }

    public List<Map<String, Object>> reservations(List<LigneReservation> lignes) {
        List<Map<String, Object>> sortie = new ArrayList<>();
        for (LigneReservation ligne : lignes) {
            sortie.add(reservation(ligne));
        }
        return sortie;
    }

    public Map<String, Object> trajet(Map<String, Object> destination,
                                      List<LigneLouage> file) {
        int libres = file.stream()
                .filter(l -> EtatLouage.RESERVABLES.contains(l.etatEnum()))
                .mapToInt(LigneLouage::placesLibres).sum();
        Map<String, Object> sortie = new LinkedHashMap<>();
        sortie.put("id", parametres.getId() + ":trajet:" + destination.get("id"));
        sortie.put("station_id", parametres.getId());
        sortie.put("ville_depart", parametres.getVille());
        sortie.put("ville_arrivee", destination.get("ville"));
        sortie.put("distance_km", destination.get("distance_km"));
        sortie.put("duree_minutes", destination.get("duree_minutes"));
        sortie.put("tarif_dt", destination.get("tarif_dt"));
        sortie.put("louages_en_file", file.size());
        sortie.put("places_disponibles_immediates", libres);
        return sortie;
    }

    public Map<String, Object> estimation(StatistiqueService.Estimation source) {
        Map<String, Object> sortie = new LinkedHashMap<>();
        sortie.put("louage_id", source.louageId());
        sortie.put("destination", source.destination());
        sortie.put("places_manquantes", source.placesManquantes());
        sortie.put("taux_arrivee_par_heure", source.tauxArriveeParHeure());
        sortie.put("minutes_estimees", source.minutesEstimees());
        sortie.put("minutes_min", source.minutesMin());
        sortie.put("minutes_max", source.minutesMax());
        sortie.put("qualite", source.qualite());
        sortie.put("methode", source.methode());
        sortie.put("observations", source.observations());
        sortie.put("explication", source.explication());
        return sortie;
    }

    public Map<String, Object> historiqueDepart(Map<String, Object> ligne) {
        int passagers = ((Number) ligne.get("nb_passagers")).intValue();
        int capacite = ((Number) ligne.get("capacite")).intValue();
        Map<String, Object> sortie = new LinkedHashMap<>();
        sortie.put("id", ligne.get("id"));
        sortie.put("destination", ligne.get("destination"));
        sortie.put("immatriculation", ligne.get("immatriculation"));
        sortie.put("depart_le", ligne.get("depart_le"));
        sortie.put("arrivee_le", ligne.get("arrivee_le"));
        sortie.put("duree_remplissage_minutes", ligne.get("duree_remplissage_minutes"));
        sortie.put("nb_passagers", passagers);
        sortie.put("capacite", capacite);
        sortie.put("taux_occupation",
                capacite == 0 ? 0 : Math.round(passagers * 1000.0 / capacite) / 1000.0);
        sortie.put("jour_semaine", ligne.get("jour_semaine"));
        sortie.put("creneau_heure", ligne.get("creneau_heure"));
        sortie.put("origine", ligne.get("origine"));
        return sortie;
    }
}
