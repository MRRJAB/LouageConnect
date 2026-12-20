package tn.louageconnect.gafsa.ws;

import java.util.List;
import java.util.Map;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.ws.server.endpoint.annotation.Endpoint;
import org.springframework.ws.server.endpoint.annotation.PayloadRoot;
import org.springframework.ws.server.endpoint.annotation.RequestPayload;
import org.springframework.ws.server.endpoint.annotation.ResponsePayload;

import tn.louageconnect.gafsa.config.ParametresStation;
import tn.louageconnect.gafsa.domain.ErreurMetier;
import tn.louageconnect.gafsa.domain.Horloge;
import tn.louageconnect.gafsa.domain.LigneLouage;
import tn.louageconnect.gafsa.domain.LigneReservation;
import tn.louageconnect.gafsa.repository.StationRepository;
import tn.louageconnect.gafsa.service.EvenementService;
import tn.louageconnect.gafsa.service.LouageService;
import tn.louageconnect.gafsa.service.ReservationService;
import tn.louageconnect.gafsa.service.SeedService;
import tn.louageconnect.gafsa.service.StatistiqueService;
import tn.louageconnect.gafsa.ws.contrat.AnnulerReservationRequest;
import tn.louageconnect.gafsa.ws.contrat.AnnulerReservationResponse;
import tn.louageconnect.gafsa.ws.contrat.BalayerExpirationsRequest;
import tn.louageconnect.gafsa.ws.contrat.BalayerExpirationsResponse;
import tn.louageconnect.gafsa.ws.contrat.CheckInPassagerRequest;
import tn.louageconnect.gafsa.ws.contrat.CheckInPassagerResponse;
import tn.louageconnect.gafsa.ws.contrat.ConfirmerArriveeRequest;
import tn.louageconnect.gafsa.ws.contrat.ConfirmerArriveeResponse;
import tn.louageconnect.gafsa.ws.contrat.ConfirmerDepartRequest;
import tn.louageconnect.gafsa.ws.contrat.ConfirmerDepartResponse;
import tn.louageconnect.gafsa.ws.contrat.ConfirmerReservationRequest;
import tn.louageconnect.gafsa.ws.contrat.ConfirmerReservationResponse;
import tn.louageconnect.gafsa.ws.contrat.CreerLouageRequest;
import tn.louageconnect.gafsa.ws.contrat.CreerLouageResponse;
import tn.louageconnect.gafsa.ws.contrat.DeclarerIndisponibleRequest;
import tn.louageconnect.gafsa.ws.contrat.DeclarerIndisponibleResponse;
import tn.louageconnect.gafsa.ws.contrat.EnregistrerPassagerRequest;
import tn.louageconnect.gafsa.ws.contrat.EnregistrerPassagerResponse;
import tn.louageconnect.gafsa.ws.contrat.GetChauffeursRequest;
import tn.louageconnect.gafsa.ws.contrat.GetChauffeursResponse;
import tn.louageconnect.gafsa.ws.contrat.GetDestinationsRequest;
import tn.louageconnect.gafsa.ws.contrat.GetDestinationsResponse;
import tn.louageconnect.gafsa.ws.contrat.GetDisponibiliteRequest;
import tn.louageconnect.gafsa.ws.contrat.GetDisponibiliteResponse;
import tn.louageconnect.gafsa.ws.contrat.GetEstimationAttenteRequest;
import tn.louageconnect.gafsa.ws.contrat.GetEstimationAttenteResponse;
import tn.louageconnect.gafsa.ws.contrat.GetHistoriqueDepartsRequest;
import tn.louageconnect.gafsa.ws.contrat.GetHistoriqueDepartsResponse;
import tn.louageconnect.gafsa.ws.contrat.GetLouagesRequest;
import tn.louageconnect.gafsa.ws.contrat.GetLouagesResponse;
import tn.louageconnect.gafsa.ws.contrat.GetOrdreDepartRequest;
import tn.louageconnect.gafsa.ws.contrat.GetOrdreDepartResponse;
import tn.louageconnect.gafsa.ws.contrat.GetReservationRequest;
import tn.louageconnect.gafsa.ws.contrat.GetReservationResponse;
import tn.louageconnect.gafsa.ws.contrat.GetSanteRequest;
import tn.louageconnect.gafsa.ws.contrat.GetSanteResponse;
import tn.louageconnect.gafsa.ws.contrat.GetTarifRequest;
import tn.louageconnect.gafsa.ws.contrat.GetTarifResponse;
import tn.louageconnect.gafsa.ws.contrat.GetTrajetsRequest;
import tn.louageconnect.gafsa.ws.contrat.GetTrajetsResponse;
import tn.louageconnect.gafsa.ws.contrat.GetVehiculesRequest;
import tn.louageconnect.gafsa.ws.contrat.GetVehiculesResponse;
import tn.louageconnect.gafsa.ws.contrat.ReglerHorlogeRequest;
import tn.louageconnect.gafsa.ws.contrat.ReglerHorlogeResponse;
import tn.louageconnect.gafsa.ws.contrat.ReinitialiserRequest;
import tn.louageconnect.gafsa.ws.contrat.ReinitialiserResponse;
import tn.louageconnect.gafsa.ws.contrat.ReserverPlaceRequest;
import tn.louageconnect.gafsa.ws.contrat.ReserverPlaceResponse;

/**
 * Point d'accès SOAP de la station de Gafsa.
 *
 * <p>Chaque opération est déclarée dans le schéma XSD (contract-first). Les
 * messages entrants et sortants sont validés contre ce schéma, et toute erreur
 * fonctionnelle est renvoyée sous forme de SOAP Fault portant un code stable.</p>
 *
 * <p>Autorisation : la plateforme partenaire (clé de service) peut consulter et
 * gérer des réservations ; les opérations d'exploitation de la station exigent
 * un jeton d'agent ; l'horloge de simulation et la réinitialisation exigent la
 * clé d'administration.</p>
 */
@Endpoint
public class StationEndpoint {

    private static final String NS = "http://louageconnect.tn/station/gafsa";
    private static final Logger JOURNAL = LoggerFactory.getLogger(StationEndpoint.class);

    private final StationRepository depot;
    private final ParametresStation parametres;
    private final Horloge horloge;
    private final LouageService louages;
    private final ReservationService reservations;
    private final StatistiqueService statistiques;
    private final EvenementService evenements;
    private final SeedService donnees;
    private final MappeurSoap mappeur;

    public StationEndpoint(StationRepository depot, ParametresStation parametres, Horloge horloge,
                           LouageService louages, ReservationService reservations,
                           StatistiqueService statistiques, EvenementService evenements,
                           SeedService donnees, MappeurSoap mappeur) {
        this.depot = depot;
        this.parametres = parametres;
        this.horloge = horloge;
        this.louages = louages;
        this.reservations = reservations;
        this.statistiques = statistiques;
        this.evenements = evenements;
        this.donnees = donnees;
        this.mappeur = mappeur;
    }

    // =================================================================== //
    // Consultation
    // =================================================================== //
    @PayloadRoot(namespace = NS, localPart = "GetTrajetsRequest")
    @ResponsePayload
    public GetTrajetsResponse getTrajets(@RequestPayload GetTrajetsRequest requete) {
        ContexteAppel.courant();
        GetTrajetsResponse reponse = new GetTrajetsResponse();
        for (Map<String, Object> destination : depot.destinations(true)) {
            reponse.getTrajet().add(mappeur.trajet(destination));
        }
        return reponse;
    }

    @PayloadRoot(namespace = NS, localPart = "GetLouagesRequest")
    @ResponsePayload
    public GetLouagesResponse getLouages(@RequestPayload GetLouagesRequest requete) {
        ContexteAppel.courant();
        String etat = requete.getEtat() == null ? null : requete.getEtat().value();
        boolean actifs = Boolean.TRUE.equals(requete.isActifsSeulement());
        GetLouagesResponse reponse = new GetLouagesResponse();
        reponse.getLouage().addAll(
                mappeur.louages(depot.louages(requete.getDestination(), etat, actifs)));
        return reponse;
    }

    @PayloadRoot(namespace = NS, localPart = "GetDisponibiliteRequest")
    @ResponsePayload
    public GetDisponibiliteResponse getDisponibilite(
            @RequestPayload GetDisponibiliteRequest requete) {
        ContexteAppel.courant();
        LigneLouage ligne = louages.obtenirLouage(requete.getLouageId());
        GetDisponibiliteResponse reponse = new GetDisponibiliteResponse();
        reponse.setDisponibilite(mappeur.disponibilite(ligne));
        return reponse;
    }

    @PayloadRoot(namespace = NS, localPart = "GetTarifRequest")
    @ResponsePayload
    public GetTarifResponse getTarif(@RequestPayload GetTarifRequest requete) {
        ContexteAppel.courant();
        GetTarifResponse reponse = new GetTarifResponse();
        if (requete.getDestination() != null && !requete.getDestination().isBlank()) {
            Map<String, Object> destination = depot.destinationParVille(requete.getDestination())
                    .orElseThrow(() -> ErreurMetier.introuvable("Destination « "
                            + requete.getDestination() + " » non desservie."));
            reponse.getTarif().add(mappeur.tarif(destination));
        } else {
            for (Map<String, Object> destination : depot.destinations(true)) {
                reponse.getTarif().add(mappeur.tarif(destination));
            }
        }
        return reponse;
    }

    @PayloadRoot(namespace = NS, localPart = "GetOrdreDepartRequest")
    @ResponsePayload
    public GetOrdreDepartResponse getOrdreDepart(@RequestPayload GetOrdreDepartRequest requete) {
        ContexteAppel.courant();
        GetOrdreDepartResponse reponse = new GetOrdreDepartResponse();
        for (Map<String, Object> bloc : statistiques.informationsDeparts(requete.getDestination())) {
            reponse.getOrdreDepart().add(mappeur.ordreDepart(bloc));
        }
        return reponse;
    }

    @PayloadRoot(namespace = NS, localPart = "GetHistoriqueDepartsRequest")
    @ResponsePayload
    public GetHistoriqueDepartsResponse getHistoriqueDeparts(
            @RequestPayload GetHistoriqueDepartsRequest requete) {
        ContexteAppel.courant();
        int limite = requete.getLimite() == null ? 100 : Math.min(requete.getLimite(), 1000);
        GetHistoriqueDepartsResponse reponse = new GetHistoriqueDepartsResponse();
        for (Map<String, Object> ligne : depot.historiqueDeparts(requete.getDestination(), limite)) {
            reponse.getDepart().add(mappeur.historiqueDepart(ligne));
        }
        return reponse;
    }

    @PayloadRoot(namespace = NS, localPart = "GetEstimationAttenteRequest")
    @ResponsePayload
    public GetEstimationAttenteResponse getEstimationAttente(
            @RequestPayload GetEstimationAttenteRequest requete) {
        ContexteAppel.courant();
        GetEstimationAttenteResponse reponse = new GetEstimationAttenteResponse();
        reponse.setEstimation(mappeur.estimation(
                statistiques.estimerAttente(requete.getLouageId())));
        return reponse;
    }

    // =================================================================== //
    // Réservations
    // =================================================================== //
    @PayloadRoot(namespace = NS, localPart = "ReserverPlaceRequest")
    @ResponsePayload
    public ReserverPlaceResponse reserverPlace(@RequestPayload ReserverPlaceRequest requete) {
        ContexteAppel contexte = ContexteAppel.courant();
        int nbPlaces = requete.getNbPlaces() == null ? 1 : requete.getNbPlaces();
        String source = requete.getSource() == null ? "EN_LIGNE" : requete.getSource().value();
        String correlationId = requete.getCorrelationId() != null
                ? requete.getCorrelationId() : contexte.correlationId();
        ReservationService.ResultatReservation resultat = reservations.creer(
                requete.getLouageId(), requete.getNomPassager(), nbPlaces,
                requete.getTelephone(), source, correlationId, requete.getCleIdempotence());
        JOURNAL.info("ReserverPlace {} place(s) sur {} -> {} (rejeu idempotent : {})",
                nbPlaces, requete.getLouageId(), resultat.reservation().code(),
                resultat.dejaExistante());
        ReserverPlaceResponse reponse = new ReserverPlaceResponse();
        reponse.setReservation(mappeur.reservation(resultat.reservation()));
        reponse.setDejaExistante(resultat.dejaExistante());
        return reponse;
    }

    @PayloadRoot(namespace = NS, localPart = "GetReservationRequest")
    @ResponsePayload
    public GetReservationResponse getReservation(@RequestPayload GetReservationRequest requete) {
        ContexteAppel.courant();
        GetReservationResponse reponse = new GetReservationResponse();
        reponse.setReservation(mappeur.reservation(reservations.obtenir(requete.getCode())));
        return reponse;
    }

    @PayloadRoot(namespace = NS, localPart = "ConfirmerReservationRequest")
    @ResponsePayload
    public ConfirmerReservationResponse confirmerReservation(
            @RequestPayload ConfirmerReservationRequest requete) {
        ContexteAppel.courant();
        LigneReservation reservation = reservations.confirmer(requete.getCode());
        ConfirmerReservationResponse reponse = new ConfirmerReservationResponse();
        reponse.setReservation(mappeur.reservation(reservation));
        return reponse;
    }

    @PayloadRoot(namespace = NS, localPart = "AnnulerReservationRequest")
    @ResponsePayload
    public AnnulerReservationResponse annulerReservation(
            @RequestPayload AnnulerReservationRequest requete) {
        ContexteAppel.courant();
        LigneReservation reservation = reservations.annuler(requete.getCode(), requete.getMotif());
        AnnulerReservationResponse reponse = new AnnulerReservationResponse();
        reponse.setReservation(mappeur.reservation(reservation));
        return reponse;
    }

    @PayloadRoot(namespace = NS, localPart = "CheckInPassagerRequest")
    @ResponsePayload
    public CheckInPassagerResponse checkInPassager(
            @RequestPayload CheckInPassagerRequest requete) {
        ContexteAppel.courant();
        LigneReservation reservation = reservations.checkIn(requete.getCode());
        CheckInPassagerResponse reponse = new CheckInPassagerResponse();
        reponse.setReservation(mappeur.reservation(reservation));
        return reponse;
    }

    // =================================================================== //
    // Exploitation de la station (jeton d'agent requis)
    // =================================================================== //
    @PayloadRoot(namespace = NS, localPart = "EnregistrerPassagerRequest")
    @ResponsePayload
    public EnregistrerPassagerResponse enregistrerPassager(
            @RequestPayload EnregistrerPassagerRequest requete) {
        ContexteAppel.courant().exigerAgent("EnregistrerPassager");
        int nbPlaces = requete.getNbPlaces() == null ? 1 : requete.getNbPlaces();
        Map<String, Object> passager = louages.enregistrerPassagerPhysique(
                requete.getLouageId(), requete.getNom(), nbPlaces);
        EnregistrerPassagerResponse reponse = new EnregistrerPassagerResponse();
        reponse.setPassager(mappeur.passager(passager));
        return reponse;
    }

    @PayloadRoot(namespace = NS, localPart = "ConfirmerDepartRequest")
    @ResponsePayload
    public ConfirmerDepartResponse confirmerDepart(
            @RequestPayload ConfirmerDepartRequest requete) {
        ContexteAppel.courant().exigerAgent("ConfirmerDepart");
        LouageService.ResultatDepart resultat = louages.confirmerDepart(
                requete.getLouageId(), Boolean.TRUE.equals(requete.isForce()), requete.getMotif());
        ConfirmerDepartResponse reponse = new ConfirmerDepartResponse();
        reponse.setLouage(mappeur.louage(resultat.louage()));
        reponse.getReservationLiberee().addAll(resultat.reservationsLiberees());
        reponse.setLouageSuivant(resultat.louageSuivant() == null ? null
                : louages.idGlobal(resultat.louageSuivant()));
        reponse.setDureeRemplissageMinutes(resultat.dureeRemplissageMinutes());
        return reponse;
    }

    @PayloadRoot(namespace = NS, localPart = "ConfirmerArriveeRequest")
    @ResponsePayload
    public ConfirmerArriveeResponse confirmerArrivee(
            @RequestPayload ConfirmerArriveeRequest requete) {
        ContexteAppel.courant().exigerAgent("ConfirmerArrivee");
        ConfirmerArriveeResponse reponse = new ConfirmerArriveeResponse();
        reponse.setLouage(mappeur.louage(
                louages.confirmerArrivee(requete.getLouageId(), requete.getMotif())));
        return reponse;
    }

    @PayloadRoot(namespace = NS, localPart = "CreerLouageRequest")
    @ResponsePayload
    public CreerLouageResponse creerLouage(@RequestPayload CreerLouageRequest requete) {
        ContexteAppel.courant().exigerAgent("CreerLouage");
        CreerLouageResponse reponse = new CreerLouageResponse();
        reponse.setLouage(mappeur.louage(
                louages.creerLouage(requete.getVehiculeId(), requete.getDestinationId())));
        return reponse;
    }

    @PayloadRoot(namespace = NS, localPart = "DeclarerIndisponibleRequest")
    @ResponsePayload
    public DeclarerIndisponibleResponse declarerIndisponible(
            @RequestPayload DeclarerIndisponibleRequest requete) {
        ContexteAppel.courant().exigerAgent("DeclarerIndisponible");
        DeclarerIndisponibleResponse reponse = new DeclarerIndisponibleResponse();
        reponse.setLouage(mappeur.louage(
                louages.declarerIndisponible(requete.getLouageId(), requete.getMotif())));
        return reponse;
    }

    // =================================================================== //
    // Référentiel
    // =================================================================== //
    @PayloadRoot(namespace = NS, localPart = "GetChauffeursRequest")
    @ResponsePayload
    public GetChauffeursResponse getChauffeurs(@RequestPayload GetChauffeursRequest requete) {
        ContexteAppel.courant();
        GetChauffeursResponse reponse = new GetChauffeursResponse();
        for (Map<String, Object> ligne : depot.chauffeurs()) {
            reponse.getChauffeur().add(mappeur.chauffeur(ligne));
        }
        return reponse;
    }

    @PayloadRoot(namespace = NS, localPart = "GetVehiculesRequest")
    @ResponsePayload
    public GetVehiculesResponse getVehicules(@RequestPayload GetVehiculesRequest requete) {
        ContexteAppel.courant();
        GetVehiculesResponse reponse = new GetVehiculesResponse();
        for (Map<String, Object> ligne : depot.vehicules()) {
            reponse.getVehicule().add(mappeur.vehicule(ligne));
        }
        return reponse;
    }

    @PayloadRoot(namespace = NS, localPart = "GetDestinationsRequest")
    @ResponsePayload
    public GetDestinationsResponse getDestinations(
            @RequestPayload GetDestinationsRequest requete) {
        ContexteAppel.courant();
        GetDestinationsResponse reponse = new GetDestinationsResponse();
        for (Map<String, Object> ligne : depot.destinations(false)) {
            reponse.getDestination().add(mappeur.destination(ligne));
        }
        return reponse;
    }

    // =================================================================== //
    // Santé, administration, simulation
    // =================================================================== //
    @PayloadRoot(namespace = NS, localPart = "GetSanteRequest")
    @ResponsePayload
    public GetSanteResponse getSante(@RequestPayload GetSanteRequest requete) {
        ContexteAppel.courant();
        GetSanteResponse reponse = new GetSanteResponse();
        reponse.setStatut("OK");
        reponse.setStationId(parametres.getId());
        reponse.setStationNom(parametres.getNom());
        reponse.setVille(parametres.getVille());
        reponse.setVersionContrat(parametres.getVersionContrat());
        reponse.setProtocole("SOAP");
        reponse.setBaseDeDonnees(java.nio.file.Paths.get(parametres.getCheminBase())
                .getFileName().toString());
        reponse.setLouagesActifs(depot.compter(
                "SELECT COUNT(*) FROM louages WHERE etat NOT IN "
                        + "('EN_TRAJET','ARRIVE','INDISPONIBLE')"));
        reponse.setEvenementsEnAttente(evenements.nombreEnAttente());
        reponse.setHorloge(mappeur.horloge(horloge.etat()));
        return reponse;
    }

    @PayloadRoot(namespace = NS, localPart = "ReglerHorlogeRequest")
    @ResponsePayload
    public ReglerHorlogeResponse reglerHorloge(@RequestPayload ReglerHorlogeRequest requete) {
        ContexteAppel.courant().exigerAdmin("ReglerHorloge");
        Map<String, Object> etat;
        if (requete.getReferenceSimulee() == null) {
            etat = horloge.reinitialiser();
        } else {
            double vitesse = requete.getVitesse() == null ? 1.0 : requete.getVitesse();
            etat = horloge.configurer(
                    requete.getReferenceSimulee().toGregorianCalendar().toZonedDateTime()
                            .toOffsetDateTime(), vitesse);
        }
        JOURNAL.info("Horloge de la station réglée : {}", etat);
        ReglerHorlogeResponse reponse = new ReglerHorlogeResponse();
        reponse.setHorloge(mappeur.horloge(etat));
        return reponse;
    }

    @PayloadRoot(namespace = NS, localPart = "BalayerExpirationsRequest")
    @ResponsePayload
    public BalayerExpirationsResponse balayerExpirations(
            @RequestPayload BalayerExpirationsRequest requete) {
        ContexteAppel.courant().exigerAgent("BalayerExpirations");
        List<String> expirees = reservations.balayerExpirations();
        BalayerExpirationsResponse reponse = new BalayerExpirationsResponse();
        reponse.getCode().addAll(expirees);
        return reponse;
    }

    @PayloadRoot(namespace = NS, localPart = "ReinitialiserRequest")
    @ResponsePayload
    public ReinitialiserResponse reinitialiser(@RequestPayload ReinitialiserRequest requete) {
        ContexteAppel.courant().exigerAdmin("Reinitialiser");
        if (!"REINITIALISER-GAFSA".equals(requete.getConfirmation())) {
            throw ErreurMetier.invalide(
                    "Confirmation incorrecte : la réinitialisation a été refusée.")
                    .avec("attendu", "REINITIALISER-GAFSA");
        }
        Map<String, Object> resultat = donnees.reinitialiser();
        ReinitialiserResponse reponse = new ReinitialiserResponse();
        reponse.setStatut(String.valueOf(resultat.getOrDefault("statut", "initialisee")));
        reponse.setChauffeurs(entier(resultat.get("chauffeurs")));
        reponse.setVehicules(entier(resultat.get("vehicules")));
        reponse.setDestinations(entier(resultat.get("destinations")));
        reponse.setArriveesHistoriques(entier(resultat.get("arriveesHistoriques")));
        reponse.setDepartsHistoriques(entier(resultat.get("departsHistoriques")));
        reponse.setLouagesEnFile(entier(resultat.get("louagesEnFile")));
        return reponse;
    }

    private static int entier(Object valeur) {
        return valeur instanceof Number nombre ? nombre.intValue() : 0;
    }
}
