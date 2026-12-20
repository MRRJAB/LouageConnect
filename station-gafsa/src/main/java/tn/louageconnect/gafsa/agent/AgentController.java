package tn.louageconnect.gafsa.agent;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

import jakarta.validation.Valid;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Positive;
import jakarta.validation.constraints.Size;
import tn.louageconnect.gafsa.config.ParametresStation;
import tn.louageconnect.gafsa.domain.ErreurMetier;
import tn.louageconnect.gafsa.domain.Horloge;
import tn.louageconnect.gafsa.domain.LigneLouage;
import tn.louageconnect.gafsa.repository.StationRepository;
import tn.louageconnect.gafsa.service.EvenementService;
import tn.louageconnect.gafsa.service.LouageService;
import tn.louageconnect.gafsa.service.ReservationService;
import tn.louageconnect.gafsa.service.SecuriteService;
import tn.louageconnect.gafsa.service.SeedService;
import tn.louageconnect.gafsa.service.StatistiqueService;
import tn.louageconnect.gafsa.ws.ContexteAppel;

/**
 * Façade HTTP/JSON de l'espace agent de la station de Gafsa.
 *
 * <p>Elle s'appuie sur la même couche métier que les services SOAP. Elle reste
 * utilisable lorsque LouageConnect est arrêté : l'espace agent de la station
 * fonctionne de façon totalement autonome.</p>
 */
@RestController
@RequestMapping(path = "/agent", produces = "application/json")
public class AgentController {

    public record DemandeJeton(@NotBlank String identifiant, @NotBlank String mot_de_passe) {
    }

    public record CreationChauffeur(
            @NotBlank @Size(min = 2, max = 80) String nom,
            @NotBlank @Size(min = 6, max = 20) String telephone,
            @NotBlank @Size(min = 3, max = 30) String numero_permis) {
    }

    public record CreationVehicule(
            @NotBlank @Size(min = 3, max = 20) String immatriculation,
            @NotBlank @Size(min = 2, max = 50) String modele,
            @Min(1) @Max(20) int capacite,
            Integer chauffeur_id) {
    }

    public record CreationDestination(
            @NotBlank @Size(min = 2, max = 60) String ville,
            @Positive double distance_km,
            @Positive int duree_minutes,
            @Positive double tarif_dt) {
    }

    public record EnregistrementPassager(
            @NotBlank @Size(min = 2, max = 80) String nom,
            Integer nb_places) {
    }

    public record CreationReservation(
            @NotBlank String louage_id,
            @NotBlank @Size(min = 2, max = 80) String nom_passager,
            String telephone,
            Integer nb_places,
            String source,
            String correlation_id) {
    }

    public record ActionReservation(@NotBlank String action, String motif) {
    }

    public record DemandeDepart(Boolean force, String motif) {
    }

    public record DemandeMotif(String motif) {
    }

    public record ReglageHorloge(String reference_simulee, Double vitesse) {
    }

    private final StationRepository depot;
    private final ParametresStation parametres;
    private final Horloge horloge;
    private final SecuriteService securite;
    private final LouageService louages;
    private final ReservationService reservations;
    private final StatistiqueService statistiques;
    private final EvenementService evenements;
    private final SeedService donnees;
    private final MappeurJson mappeur;

    public AgentController(StationRepository depot, ParametresStation parametres, Horloge horloge,
                           SecuriteService securite, LouageService louages,
                           ReservationService reservations, StatistiqueService statistiques,
                           EvenementService evenements, SeedService donnees, MappeurJson mappeur) {
        this.depot = depot;
        this.parametres = parametres;
        this.horloge = horloge;
        this.securite = securite;
        this.louages = louages;
        this.reservations = reservations;
        this.statistiques = statistiques;
        this.evenements = evenements;
        this.donnees = donnees;
        this.mappeur = mappeur;
    }

    // ================================================================== //
    // Authentification et santé (accès libre)
    // ================================================================== //
    @PostMapping("/auth/token")
    public Map<String, Object> jeton(@Valid @RequestBody DemandeJeton demande) {
        Map<String, Object> utilisateur = depot.utilisateur(demande.identifiant())
                .orElseThrow(() -> ErreurMetier.nonAuthentifie(
                        "Identifiant ou mot de passe incorrect."));
        if (!securite.verifierMotDePasse(demande.mot_de_passe(),
                String.valueOf(utilisateur.get("mot_de_passe_hash")))) {
            throw ErreurMetier.nonAuthentifie("Identifiant ou mot de passe incorrect.");
        }
        String role = String.valueOf(utilisateur.get("role"));
        String nom = String.valueOf(utilisateur.get("nom_complet"));
        Map<String, Object> sortie = new LinkedHashMap<>();
        sortie.put("access_token", securite.creerJeton(demande.identifiant(), role, nom));
        sortie.put("token_type", "bearer");
        sortie.put("expire_dans", securite.dureeJetonSecondes());
        sortie.put("role", role);
        sortie.put("nom_complet", nom);
        sortie.put("station_id", parametres.getId());
        return sortie;
    }

    @GetMapping("/sante")
    public Map<String, Object> sante() {
        Map<String, Object> sortie = new LinkedHashMap<>();
        sortie.put("statut", "OK");
        sortie.put("station_id", parametres.getId());
        sortie.put("station_nom", parametres.getNom());
        sortie.put("ville", parametres.getVille());
        sortie.put("version_contrat", parametres.getVersionContrat());
        sortie.put("protocole", "SOAP");
        sortie.put("horloge", horloge.etat());
        sortie.put("base_de_donnees",
                java.nio.file.Paths.get(parametres.getCheminBase()).getFileName().toString());
        sortie.put("louages_actifs", depot.compter(
                "SELECT COUNT(*) FROM louages WHERE etat NOT IN "
                        + "('EN_TRAJET','ARRIVE','INDISPONIBLE')"));
        sortie.put("evenements_en_attente", evenements.nombreEnAttente());
        return sortie;
    }

    @GetMapping("/contrat")
    public Map<String, Object> contrat() {
        Map<String, Object> sortie = new LinkedHashMap<>();
        sortie.put("station_id", parametres.getId());
        sortie.put("station_nom", parametres.getNom());
        sortie.put("ville", parametres.getVille());
        sortie.put("protocole", "SOAP");
        sortie.put("version_contrat", parametres.getVersionContrat());
        sortie.put("wsdl", "/ws/station.wsdl");
        sortie.put("xsd", "/ws/station-gafsa.xsd");
        sortie.put("point_acces_soap", "/ws");
        sortie.put("facade_agent", "/agent/**");
        sortie.put("namespace", "http://louageconnect.tn/station/gafsa");
        sortie.put("operations", List.of(
                "GetTrajets", "GetLouages", "GetDisponibilite", "GetTarif", "GetOrdreDepart",
                "GetHistoriqueDeparts", "GetEstimationAttente", "ReserverPlace",
                "GetReservation", "ConfirmerReservation", "AnnulerReservation",
                "CheckInPassager", "EnregistrerPassager", "ConfirmerDepart", "ConfirmerArrivee",
                "CreerLouage", "DeclarerIndisponible", "GetChauffeurs", "GetVehicules",
                "GetDestinations", "GetSante", "ReglerHorloge", "BalayerExpirations",
                "Reinitialiser"));
        return sortie;
    }

    @GetMapping("/auth/moi")
    public Map<String, Object> identite() {
        ContexteAppel contexte = ContexteAppel.courant();
        Map<String, Object> sortie = new LinkedHashMap<>();
        sortie.put("identite", contexte.identite());
        sortie.put("role", contexte.role());
        sortie.put("station_id", parametres.getId());
        return sortie;
    }

    // ================================================================== //
    // Tableau de bord
    // ================================================================== //
    @GetMapping("/tableau-bord")
    public Map<String, Object> tableauBord() {
        ContexteAppel.courant();
        List<LigneLouage> actifs = depot.louages(null, null, true);
        Map<String, Integer> parEtat = new LinkedHashMap<>();
        for (LigneLouage ligne : actifs) {
            parEtat.merge(ligne.etat(), 1, Integer::sum);
        }
        Map<String, Object> regles = new LinkedHashMap<>();
        regles.put("seuil_presque_complet", parametres.getRegles().getSeuilPresqueComplet());
        regles.put("duree_blocage_secondes", parametres.getRegles().getDureeBlocageSecondes());
        regles.put("delai_presentation_secondes",
                parametres.getRegles().getDelaiPresentationSecondes());
        regles.put("quota_reservation_en_ligne",
                parametres.getRegles().getQuotaReservationEnLigne());
        regles.put("occupation_min_depart_force",
                parametres.getRegles().getOccupationMinDepartForce());

        Map<String, Object> sortie = new LinkedHashMap<>();
        sortie.put("station_id", parametres.getId());
        sortie.put("station_nom", parametres.getNom());
        sortie.put("ville", parametres.getVille());
        sortie.put("genere_le", horloge.iso());
        sortie.put("louages_actifs", actifs.size());
        sortie.put("louages_par_etat", parEtat);
        sortie.put("places_libres_total", actifs.stream()
                .filter(l -> tn.louageconnect.gafsa.domain.EtatLouage.RESERVABLES
                        .contains(l.etatEnum()))
                .mapToInt(LigneLouage::placesLibres).sum());
        sortie.put("passagers_presents_total",
                actifs.stream().mapToInt(LigneLouage::placesOccupees).sum());
        sortie.put("reservations_en_cours", depot.compter(
                "SELECT COUNT(*) FROM reservations WHERE etat IN "
                        + "('TEMPORAIRE','CONFIRMEE','CHECK_IN_EFFECTUE')"));
        sortie.put("departs_du_jour", depot.compter(
                "SELECT COUNT(*) FROM historique_departs WHERE substr(depart_le,1,10) = ?",
                horloge.iso().substring(0, 10)));
        sortie.put("regles_metier", regles);
        return sortie;
    }

    // ================================================================== //
    // Référentiel
    // ================================================================== //
    @GetMapping("/chauffeurs")
    public List<Map<String, Object>> chauffeurs() {
        ContexteAppel.courant();
        return depot.chauffeurs();
    }

    @PostMapping("/chauffeurs")
    @ResponseStatus(HttpStatus.CREATED)
    public Map<String, Object> creerChauffeur(@Valid @RequestBody CreationChauffeur demande) {
        ContexteAppel.courant().exigerAgent("creerChauffeur");
        if (depot.compter("SELECT COUNT(*) FROM chauffeurs WHERE numero_permis = ?",
                demande.numero_permis()) > 0) {
            throw new ErreurMetier("PERMIS_DEJA_ENREGISTRE",
                    "Le permis " + demande.numero_permis() + " est déjà enregistré.");
        }
        depot.jdbc().update(
                "INSERT INTO chauffeurs (nom, telephone, numero_permis) VALUES (?,?,?)",
                demande.nom().trim(), demande.telephone().trim(),
                demande.numero_permis().trim());
        Long id = depot.jdbc().queryForObject("SELECT last_insert_rowid()", Long.class);
        return depot.chauffeurParId(id.intValue()).orElseThrow();
    }

    @PatchMapping("/chauffeurs/{id}")
    public Map<String, Object> basculerChauffeur(@PathVariable int id,
                                                  @RequestParam boolean actif) {
        ContexteAppel.courant().exigerAgent("basculerChauffeur");
        if (depot.chauffeurParId(id).isEmpty()) {
            throw ErreurMetier.introuvable("Chauffeur " + id + " introuvable.");
        }
        depot.jdbc().update("UPDATE chauffeurs SET actif = ? WHERE id = ?", actif ? 1 : 0, id);
        return depot.chauffeurParId(id).orElseThrow();
    }

    @GetMapping("/vehicules")
    public List<Map<String, Object>> vehicules() {
        ContexteAppel.courant();
        return depot.vehicules();
    }

    @PostMapping("/vehicules")
    @ResponseStatus(HttpStatus.CREATED)
    public Map<String, Object> creerVehicule(@Valid @RequestBody CreationVehicule demande) {
        ContexteAppel.courant().exigerAgent("creerVehicule");
        if (demande.chauffeur_id() != null
                && depot.chauffeurParId(demande.chauffeur_id()).isEmpty()) {
            throw ErreurMetier.introuvable("Chauffeur " + demande.chauffeur_id() + " introuvable.");
        }
        if (depot.compter("SELECT COUNT(*) FROM vehicules WHERE immatriculation = ?",
                demande.immatriculation().trim().toUpperCase()) > 0) {
            throw new ErreurMetier("IMMATRICULATION_EXISTANTE",
                    "Le véhicule " + demande.immatriculation() + " existe déjà.");
        }
        depot.jdbc().update("""
                INSERT INTO vehicules (immatriculation, modele, capacite, chauffeur_id)
                VALUES (?,?,?,?)
                """, demande.immatriculation().trim().toUpperCase(), demande.modele().trim(),
                demande.capacite(), demande.chauffeur_id());
        Long id = depot.jdbc().queryForObject("SELECT last_insert_rowid()", Long.class);
        return depot.vehiculeParId(id.intValue()).orElseThrow();
    }

    @PatchMapping("/vehicules/{id}")
    public Map<String, Object> basculerVehicule(@PathVariable int id,
                                                 @RequestParam boolean actif) {
        ContexteAppel.courant().exigerAgent("basculerVehicule");
        if (depot.vehiculeParId(id).isEmpty()) {
            throw ErreurMetier.introuvable("Véhicule " + id + " introuvable.");
        }
        depot.jdbc().update("UPDATE vehicules SET actif = ? WHERE id = ?", actif ? 1 : 0, id);
        return depot.vehiculeParId(id).orElseThrow();
    }

    @GetMapping("/destinations")
    public List<Map<String, Object>> destinations() {
        ContexteAppel.courant();
        return depot.destinations(false);
    }

    @PostMapping("/destinations")
    @ResponseStatus(HttpStatus.CREATED)
    public Map<String, Object> creerDestination(@Valid @RequestBody CreationDestination demande) {
        ContexteAppel.courant().exigerAgent("creerDestination");
        if (depot.destinationParVille(demande.ville()).isPresent()) {
            throw new ErreurMetier("DESTINATION_EXISTANTE",
                    "La destination " + demande.ville() + " existe déjà.");
        }
        depot.jdbc().update("""
                INSERT INTO destinations (ville, distance_km, duree_minutes, tarif_dt)
                VALUES (?,?,?,?)
                """, demande.ville().trim(), demande.distance_km(), demande.duree_minutes(),
                demande.tarif_dt());
        Long id = depot.jdbc().queryForObject("SELECT last_insert_rowid()", Long.class);
        return depot.destinationParId(id.intValue()).orElseThrow();
    }

    @PatchMapping("/destinations/{id}")
    public Map<String, Object> modifierDestination(
            @PathVariable int id,
            @RequestParam(required = false) Double tarif_dt,
            @RequestParam(required = false) Boolean actif) {
        ContexteAppel.courant().exigerAgent("modifierDestination");
        if (depot.destinationParId(id).isEmpty()) {
            throw ErreurMetier.introuvable("Destination " + id + " introuvable.");
        }
        if (tarif_dt != null) {
            if (tarif_dt <= 0) {
                throw ErreurMetier.invalide("Le tarif doit être strictement positif.");
            }
            depot.jdbc().update("UPDATE destinations SET tarif_dt = ? WHERE id = ?", tarif_dt, id);
        }
        if (actif != null) {
            depot.jdbc().update("UPDATE destinations SET actif = ? WHERE id = ?",
                    actif ? 1 : 0, id);
        }
        return depot.destinationParId(id).orElseThrow();
    }

    // ================================================================== //
    // Trajets, files d'attente, louages
    // ================================================================== //
    @GetMapping("/trajets")
    public List<Map<String, Object>> trajets() {
        ContexteAppel.courant();
        List<Map<String, Object>> sortie = new ArrayList<>();
        for (Map<String, Object> destination : depot.destinations(true)) {
            sortie.add(mappeur.trajet(destination,
                    depot.louages(String.valueOf(destination.get("ville")), null, true)));
        }
        return sortie;
    }

    @GetMapping("/files-attente")
    public List<Map<String, Object>> filesAttente(
            @RequestParam(required = false) String destination) {
        ContexteAppel.courant();
        List<Map<String, Object>> destinations = destination == null || destination.isBlank()
                ? depot.destinations(true)
                : List.of(depot.destinationParVille(destination).orElseThrow(() ->
                        ErreurMetier.introuvable("Destination « " + destination
                                + " » non desservie.")));
        List<Map<String, Object>> sortie = new ArrayList<>();
        for (Map<String, Object> dest : destinations) {
            Map<String, Object> bloc = new LinkedHashMap<>();
            bloc.put("destination", dest.get("ville"));
            bloc.put("louages", mappeur.louages(
                    depot.louages(String.valueOf(dest.get("ville")), null, true)));
            sortie.add(bloc);
        }
        return sortie;
    }

    @GetMapping("/louages")
    public List<Map<String, Object>> louages(
            @RequestParam(required = false) String destination,
            @RequestParam(required = false) String etat,
            @RequestParam(required = false, defaultValue = "false") boolean actifs_seulement) {
        ContexteAppel.courant();
        return mappeur.louages(depot.louages(destination, etat, actifs_seulement));
    }

    @GetMapping("/louages/{id}")
    public Map<String, Object> louage(@PathVariable String id) {
        ContexteAppel.courant();
        return mappeur.louage(louages.obtenirLouage(id));
    }

    @GetMapping("/louages/{id}/disponibilite")
    public Map<String, Object> disponibilite(@PathVariable String id) {
        ContexteAppel.courant();
        return mappeur.disponibilite(louages.obtenirLouage(id));
    }

    @GetMapping("/louages/{id}/estimation")
    public Map<String, Object> estimation(@PathVariable String id) {
        ContexteAppel.courant();
        return mappeur.estimation(statistiques.estimerAttente(id));
    }

    @GetMapping("/louages/{id}/passagers")
    public List<Map<String, Object>> passagers(@PathVariable String id) {
        ContexteAppel.courant();
        return depot.passagersDuLouage(louages.idLocal(id));
    }

    @GetMapping("/louages/{id}/reservations")
    public List<Map<String, Object>> reservationsDuLouage(@PathVariable String id) {
        ContexteAppel.courant();
        return mappeur.reservations(depot.reservationsDuLouage(louages.idLocal(id)));
    }

    @PostMapping("/louages")
    @ResponseStatus(HttpStatus.CREATED)
    public Map<String, Object> creerLouage(@RequestParam int vehicule_id,
                                            @RequestParam int destination_id) {
        ContexteAppel.courant().exigerAgent("creerLouage");
        return mappeur.louage(louages.creerLouage(vehicule_id, destination_id));
    }

    @PostMapping("/louages/{id}/passagers")
    @ResponseStatus(HttpStatus.CREATED)
    public Map<String, Object> enregistrerPassager(
            @PathVariable String id, @Valid @RequestBody EnregistrementPassager demande) {
        ContexteAppel.courant().exigerAgent("enregistrerPassager");
        int nbPlaces = demande.nb_places() == null ? 1 : demande.nb_places();
        return louages.enregistrerPassagerPhysique(id, demande.nom(), nbPlaces);
    }

    @PostMapping("/louages/{id}/depart")
    public Map<String, Object> depart(@PathVariable String id,
                                       @RequestBody(required = false) DemandeDepart demande) {
        ContexteAppel.courant().exigerAgent("confirmerDepart");
        DemandeDepart effective = demande == null ? new DemandeDepart(false, null) : demande;
        LouageService.ResultatDepart resultat = louages.confirmerDepart(
                id, Boolean.TRUE.equals(effective.force()), effective.motif());
        Map<String, Object> sortie = new LinkedHashMap<>(mappeur.louage(resultat.louage()));
        sortie.put("reservations_liberees", resultat.reservationsLiberees());
        sortie.put("louage_suivant", resultat.louageSuivant() == null ? null
                : louages.idGlobal(resultat.louageSuivant()));
        sortie.put("duree_remplissage_minutes", resultat.dureeRemplissageMinutes());
        return sortie;
    }

    @PostMapping("/louages/{id}/arrivee")
    public Map<String, Object> arrivee(@PathVariable String id,
                                        @RequestBody(required = false) DemandeMotif demande) {
        ContexteAppel.courant().exigerAgent("confirmerArrivee");
        return mappeur.louage(louages.confirmerArrivee(
                id, demande == null ? null : demande.motif()));
    }

    @PostMapping("/louages/{id}/indisponible")
    public Map<String, Object> indisponible(@PathVariable String id,
                                             @RequestParam String motif) {
        ContexteAppel.courant().exigerAgent("declarerIndisponible");
        if (motif == null || motif.isBlank()) {
            throw ErreurMetier.invalide("Le motif d'indisponibilité est obligatoire.");
        }
        return mappeur.louage(louages.declarerIndisponible(id, motif));
    }

    // ================================================================== //
    // Réservations
    // ================================================================== //
    @GetMapping("/reservations")
    public List<Map<String, Object>> reservations(
            @RequestParam(required = false) String etat,
            @RequestParam(required = false, defaultValue = "100") int limite) {
        ContexteAppel.courant();
        return mappeur.reservations(depot.reservations(etat, Math.min(limite, 500)));
    }

    @GetMapping("/reservations/{code}")
    public Map<String, Object> reservation(@PathVariable String code) {
        ContexteAppel.courant();
        return mappeur.reservation(reservations.obtenir(code));
    }

    @PostMapping("/reservations")
    public ResponseEntity<Map<String, Object>> creerReservation(
            @Valid @RequestBody CreationReservation demande,
            @RequestHeader(value = "Idempotency-Key", required = false) String cleIdempotence) {
        ContexteAppel.courant();
        int nbPlaces = demande.nb_places() == null ? 1 : demande.nb_places();
        String source = demande.source() == null || demande.source().isBlank()
                ? "GUICHET" : demande.source();
        ReservationService.ResultatReservation resultat = reservations.creer(
                demande.louage_id(), demande.nom_passager(), nbPlaces, demande.telephone(),
                source, demande.correlation_id(), cleIdempotence);
        Map<String, Object> corps = mappeur.reservation(resultat.reservation());
        return ResponseEntity.status(resultat.dejaExistante()
                ? HttpStatus.OK : HttpStatus.CREATED).body(corps);
    }

    @PatchMapping("/reservations/{code}")
    public Map<String, Object> modifierReservation(@PathVariable String code,
                                                    @Valid @RequestBody ActionReservation demande) {
        ContexteAppel.courant();
        String action = demande.action().trim().toLowerCase().replace('_', '-');
        return switch (action) {
            case "confirmer" -> mappeur.reservation(reservations.confirmer(code));
            case "check-in", "checkin" -> mappeur.reservation(reservations.checkIn(code));
            default -> throw ErreurMetier.invalide("Action « " + demande.action()
                    + " » inconnue : utilisez « confirmer » ou « check-in ».")
                    .avec("actions_valides", List.of("confirmer", "check-in"));
        };
    }

    @PostMapping("/reservations/{code}/check-in")
    public Map<String, Object> checkIn(@PathVariable String code) {
        ContexteAppel.courant();
        return mappeur.reservation(reservations.checkIn(code));
    }

    @DeleteMapping("/reservations/{code}")
    public Map<String, Object> annulerReservation(@PathVariable String code,
                                                   @RequestParam(required = false) String motif) {
        ContexteAppel.courant();
        return mappeur.reservation(reservations.annuler(code, motif));
    }

    // ================================================================== //
    // Historique, statistiques, événements
    // ================================================================== //
    @GetMapping("/historique")
    public List<Map<String, Object>> historique(
            @RequestParam(required = false) String destination,
            @RequestParam(required = false, defaultValue = "100") int limite) {
        ContexteAppel.courant();
        List<Map<String, Object>> sortie = new ArrayList<>();
        for (Map<String, Object> ligne : depot.historiqueDeparts(destination,
                Math.min(limite, 1000))) {
            sortie.add(mappeur.historiqueDepart(ligne));
        }
        return sortie;
    }

    @GetMapping("/departs")
    public List<Map<String, Object>> departs(@RequestParam(required = false) String destination) {
        ContexteAppel.courant();
        return statistiques.informationsDeparts(destination);
    }

    @GetMapping("/statistiques/frequentation")
    public Map<String, Object> frequentation() {
        ContexteAppel.courant();
        return statistiques.statistiquesFrequentation();
    }

    @GetMapping("/statistiques/taux-arrivee")
    public List<Map<String, Object>> tauxArrivee() {
        ContexteAppel.courant();
        return statistiques.tauxArriveeParDestination();
    }

    @GetMapping("/evenements")
    public Map<String, Object> journalEvenements(
            @RequestParam(required = false, defaultValue = "50") int limite) {
        ContexteAppel.courant();
        Map<String, Object> sortie = new LinkedHashMap<>();
        sortie.put("station_id", parametres.getId());
        sortie.put("en_attente", evenements.nombreEnAttente());
        sortie.put("derniers", evenements.journalLocal(Math.min(limite, 300)));
        return sortie;
    }

    @PostMapping("/admin/evenements/{eventId}/rejouer")
    public Map<String, Object> rejouerEvenement(@PathVariable String eventId) {
        ContexteAppel.courant().exigerAgent("rejouerEvenement");
        Map<String, Object> sortie = new LinkedHashMap<>();
        sortie.put("event_id", eventId);
        sortie.put("replace_en_file", evenements.rejouer(eventId));
        return sortie;
    }

    @PostMapping("/admin/evenements/rejouer-epuises")
    public Map<String, Object> rejouerEvenementsEpuises() {
        ContexteAppel.courant().exigerAgent("rejouerEvenementsEpuises");
        int remis = evenements.rejouerEpuises();
        Map<String, Object> sortie = new LinkedHashMap<>();
        sortie.put("remis_en_file", remis);
        sortie.put("en_attente", evenements.nombreEnAttente());
        return sortie;
    }

    // ================================================================== //
    // Administration et simulation
    // ================================================================== //
    @PostMapping("/admin/expirations")
    public Map<String, Object> balayerExpirations() {
        ContexteAppel.courant().exigerAgent("balayerExpirations");
        List<String> expirees = reservations.balayerExpirations();
        Map<String, Object> sortie = new LinkedHashMap<>();
        sortie.put("expirees", expirees);
        sortie.put("nombre", expirees.size());
        return sortie;
    }

    @PutMapping("/admin/horloge")
    public Map<String, Object> reglerHorloge(@RequestBody ReglageHorloge demande) {
        ContexteAppel.courant().exigerAdmin("reglerHorloge");
        if (demande.reference_simulee() == null || demande.reference_simulee().isBlank()) {
            return horloge.reinitialiser();
        }
        double vitesse = demande.vitesse() == null ? 1.0 : demande.vitesse();
        return horloge.configurer(Horloge.depuisIso(demande.reference_simulee()), vitesse);
    }

    @GetMapping("/admin/horloge")
    public Map<String, Object> lireHorloge() {
        ContexteAppel.courant();
        return horloge.etat();
    }

    @PostMapping("/admin/reinitialiser")
    public Map<String, Object> reinitialiser(@RequestParam String confirmation) {
        ContexteAppel.courant().exigerAdmin("reinitialiser");
        if (!"REINITIALISER-GAFSA".equals(confirmation)) {
            throw ErreurMetier.invalide(
                    "Confirmation incorrecte : la réinitialisation a été refusée.")
                    .avec("attendu", "REINITIALISER-GAFSA");
        }
        Map<String, Object> resultat = new LinkedHashMap<>(donnees.reinitialiser());
        resultat.put("reinitialise", true);
        return resultat;
    }
}
