package tn.louageconnect.gafsa.ws;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.LocalDateTime;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.Map;

import javax.xml.datatype.DatatypeConfigurationException;
import javax.xml.datatype.DatatypeFactory;
import javax.xml.datatype.XMLGregorianCalendar;

import org.springframework.stereotype.Component;

import tn.louageconnect.gafsa.config.ParametresStation;
import tn.louageconnect.gafsa.domain.ErreurMetier;
import tn.louageconnect.gafsa.domain.LigneLouage;
import tn.louageconnect.gafsa.domain.LigneReservation;
import tn.louageconnect.gafsa.repository.StationRepository;
import tn.louageconnect.gafsa.service.LouageService;
import tn.louageconnect.gafsa.service.StatistiqueService;
import tn.louageconnect.gafsa.ws.contrat.Chauffeur;
import tn.louageconnect.gafsa.ws.contrat.Destination;
import tn.louageconnect.gafsa.ws.contrat.Disponibilite;
import tn.louageconnect.gafsa.ws.contrat.EntreeFile;
import tn.louageconnect.gafsa.ws.contrat.EstimationAttente;
import tn.louageconnect.gafsa.ws.contrat.EtatHorloge;
import tn.louageconnect.gafsa.ws.contrat.EtatLouage;
import tn.louageconnect.gafsa.ws.contrat.EtatReservation;
import tn.louageconnect.gafsa.ws.contrat.HistoriqueDepart;
import tn.louageconnect.gafsa.ws.contrat.Louage;
import tn.louageconnect.gafsa.ws.contrat.OrdreDepart;
import tn.louageconnect.gafsa.ws.contrat.Passager;
import tn.louageconnect.gafsa.ws.contrat.QualiteEstimation;
import tn.louageconnect.gafsa.ws.contrat.Reservation;
import tn.louageconnect.gafsa.ws.contrat.SourceReservation;
import tn.louageconnect.gafsa.ws.contrat.Tarif;
import tn.louageconnect.gafsa.ws.contrat.Trajet;
import tn.louageconnect.gafsa.ws.contrat.Vehicule;

/**
 * Traduction du modèle interne de la station vers les types du contrat XSD.
 *
 * <p>Le modèle métier interne reste indépendant du contrat SOAP : seule cette
 * classe connaît les classes générées à partir du schéma.</p>
 */
@Component
public class MappeurSoap {

    /** Forme canonique exigée par {@code xs:dateTime} (secondes obligatoires). */
    private static final DateTimeFormatter FORMAT_XSD =
            DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss.SSSXXX");

    private final ParametresStation parametres;
    private final StationRepository depot;
    private final LouageService louages;
    private final DatatypeFactory fabrique;

    public MappeurSoap(ParametresStation parametres, StationRepository depot,
                       LouageService louages) {
        this.parametres = parametres;
        this.depot = depot;
        this.louages = louages;
        try {
            this.fabrique = DatatypeFactory.newInstance();
        } catch (DatatypeConfigurationException exception) {
            throw new ErreurMetier("ERREUR_INTERNE",
                    "Fabrique de types XML indisponible.", false);
        }
    }

    // ------------------------------------------------------------------ //
    // Types scalaires
    // ------------------------------------------------------------------ //
    /**
     * Convertit un horodatage interne en {@code xs:dateTime}.
     *
     * <p>Les horodatages stockés par la station peuvent omettre les secondes
     * (« 2026-12-04T20:21Z ») : la forme est valide en ISO-8601 mais pas en
     * {@code xs:dateTime}, qui exige les secondes. La valeur est donc
     * normalisée ici, en UTC, avant toute sérialisation XML.</p>
     */
    public XMLGregorianCalendar date(String iso) {
        if (iso == null || iso.isBlank()) {
            return null;
        }
        String texte = iso.trim();
        OffsetDateTime instant;
        try {
            instant = OffsetDateTime.parse(texte);
        } catch (DateTimeParseException sansDecalage) {
            try {
                instant = LocalDateTime.parse(texte).atOffset(ZoneOffset.UTC);
            } catch (DateTimeParseException autre) {
                throw new ErreurMetier("ERREUR_INTERNE",
                        "Horodatage interne illisible : " + texte, false);
            }
        }
        return fabrique.newXMLGregorianCalendar(instant
                .withOffsetSameInstant(ZoneOffset.UTC)
                .truncatedTo(ChronoUnit.MILLIS)
                .format(FORMAT_XSD));
    }

    public static BigDecimal montant(double valeur) {
        return BigDecimal.valueOf(valeur).setScale(3, RoundingMode.HALF_UP);
    }

    // ------------------------------------------------------------------ //
    // Louages
    // ------------------------------------------------------------------ //
    public Disponibilite disponibilite(LigneLouage ligne) {
        Disponibilite disponibilite = new Disponibilite();
        disponibilite.setLouageId(louages.idGlobal(ligne.id()));
        disponibilite.setPlacesCapacite(ligne.capacite());
        disponibilite.setPlacesLibres(ligne.placesLibres());
        disponibilite.setPlacesBloquees(ligne.placesBloquees());
        disponibilite.setPlacesReservees(ligne.placesReservees());
        disponibilite.setPlacesOccupees(ligne.placesOccupees());
        int restant = louages.quotaEnLigneRestant(ligne.id(), ligne.capacite());
        disponibilite.setQuotaEnLigneRestant(restant);
        disponibilite.setReservable(
                tn.louageconnect.gafsa.domain.EtatLouage.RESERVABLES.contains(ligne.etatEnum())
                        && ligne.placesLibres() > 0 && restant > 0);
        disponibilite.setEtat(EtatLouage.fromValue(ligne.etat()));
        return disponibilite;
    }

    public Louage louage(LigneLouage ligne) {
        Louage louage = new Louage();
        louage.setId(louages.idGlobal(ligne.id()));
        louage.setStationId(parametres.getId());
        louage.setVehiculeId(ligne.vehiculeId());
        louage.setImmatriculation(ligne.immatriculation());
        louage.setModele(ligne.modele());
        louage.setChauffeurNom(ligne.chauffeurNom());
        louage.setDestination(ligne.destination());
        louage.setVilleDepart(parametres.getVille());
        louage.setEtat(EtatLouage.fromValue(ligne.etat()));
        louage.setPositionFile(ligne.positionFile());
        louage.setTarifDt(montant(ligne.tarifDt()));
        louage.setDureeMinutes(ligne.dureeMinutes());
        louage.setDisponibilite(disponibilite(ligne));
        louage.setCreeLe(date(ligne.creeLe()));
        louage.setRemplissageDebutLe(date(ligne.remplissageDebutLe()));
        louage.setDepartLe(date(ligne.departLe()));
        louage.setArriveeLe(date(ligne.arriveeLe()));
        return louage;
    }

    public List<Louage> louages(List<LigneLouage> lignes) {
        return lignes.stream().map(this::louage).toList();
    }

    // ------------------------------------------------------------------ //
    // Trajets et tarifs
    // ------------------------------------------------------------------ //
    public Trajet trajet(Map<String, Object> destination) {
        int destinationId = ((Number) destination.get("id")).intValue();
        String ville = String.valueOf(destination.get("ville"));
        List<LigneLouage> file = depot.louages(ville, null, true);
        int libres = file.stream()
                .filter(l -> tn.louageconnect.gafsa.domain.EtatLouage.RESERVABLES
                        .contains(l.etatEnum()))
                .mapToInt(LigneLouage::placesLibres).sum();
        Trajet trajet = new Trajet();
        trajet.setId(parametres.getId() + ":trajet:" + destinationId);
        trajet.setStationId(parametres.getId());
        trajet.setVilleDepart(parametres.getVille());
        trajet.setVilleArrivee(ville);
        trajet.setDistanceKm(((Number) destination.get("distance_km")).doubleValue());
        trajet.setDureeMinutes(((Number) destination.get("duree_minutes")).intValue());
        trajet.setTarifDt(montant(((Number) destination.get("tarif_dt")).doubleValue()));
        trajet.setLouagesEnFile(file.size());
        trajet.setPlacesDisponiblesImmediates(libres);
        return trajet;
    }

    public Tarif tarif(Map<String, Object> destination) {
        Tarif tarif = new Tarif();
        tarif.setStationId(parametres.getId());
        tarif.setVilleDepart(parametres.getVille());
        tarif.setVilleArrivee(String.valueOf(destination.get("ville")));
        tarif.setTarifDt(montant(((Number) destination.get("tarif_dt")).doubleValue()));
        tarif.setDevise("TND");
        tarif.setDistanceKm(((Number) destination.get("distance_km")).doubleValue());
        tarif.setDureeMinutes(((Number) destination.get("duree_minutes")).intValue());
        return tarif;
    }

    // ------------------------------------------------------------------ //
    // Réservations
    // ------------------------------------------------------------------ //
    public Reservation reservation(LigneReservation ligne) {
        Reservation reservation = new Reservation();
        reservation.setCode(ligne.code());
        reservation.setStationId(parametres.getId());
        reservation.setLouageId(louages.idGlobal(ligne.louageId()));
        reservation.setDestination(ligne.destination());
        reservation.setVilleDepart(parametres.getVille());
        reservation.setNomPassager(ligne.nomPassager());
        reservation.setNbPlaces(ligne.nbPlaces());
        reservation.setEtat(EtatReservation.fromValue(ligne.etat()));
        reservation.setSource(SourceReservation.fromValue(ligne.source()));
        reservation.setTarifTotalDt(montant(ligne.tarifTotal()));
        reservation.setCreeLe(date(ligne.creeLe()));
        reservation.setExpireLe(date(ligne.expireLe()));
        reservation.setConfirmeLe(date(ligne.confirmeLe()));
        reservation.setCheckinLe(date(ligne.checkinLe()));
        reservation.setClotureLe(date(ligne.clotureLe()));
        reservation.setMotif(ligne.motif());
        reservation.setCorrelationId(ligne.correlationId());
        return reservation;
    }

    // ------------------------------------------------------------------ //
    // Historique, files d'attente, estimation
    // ------------------------------------------------------------------ //
    public HistoriqueDepart historiqueDepart(Map<String, Object> ligne) {
        HistoriqueDepart depart = new HistoriqueDepart();
        depart.setId(((Number) ligne.get("id")).intValue());
        depart.setDestination(String.valueOf(ligne.get("destination")));
        depart.setImmatriculation(ligne.get("immatriculation") == null ? null
                : String.valueOf(ligne.get("immatriculation")));
        depart.setDepartLe(date(String.valueOf(ligne.get("depart_le"))));
        depart.setArriveeLe(ligne.get("arrivee_le") == null ? null
                : date(String.valueOf(ligne.get("arrivee_le"))));
        depart.setDureeRemplissageMinutes(ligne.get("duree_remplissage_minutes") == null ? null
                : ((Number) ligne.get("duree_remplissage_minutes")).doubleValue());
        int passagers = ((Number) ligne.get("nb_passagers")).intValue();
        int capacite = ((Number) ligne.get("capacite")).intValue();
        depart.setNbPassagers(passagers);
        depart.setCapacite(capacite);
        depart.setTauxOccupation(capacite == 0 ? 0
                : Math.round(passagers * 1000.0 / capacite) / 1000.0);
        depart.setJourSemaine(((Number) ligne.get("jour_semaine")).intValue());
        depart.setCreneauHeure(((Number) ligne.get("creneau_heure")).intValue());
        depart.setOrigine(String.valueOf(ligne.get("origine")));
        return depart;
    }

    public OrdreDepart ordreDepart(Map<String, Object> bloc) {
        OrdreDepart ordre = new OrdreDepart();
        ordre.setDestination(String.valueOf(bloc.get("destination")));
        ordre.setVilleDepart(String.valueOf(bloc.get("ville_depart")));
        ordre.setTarifDt(montant(((Number) bloc.get("tarif_dt")).doubleValue()));
        ordre.setDureeMinutes(((Number) bloc.get("duree_minutes")).intValue());
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> file = (List<Map<String, Object>>) bloc.get("file");
        for (Map<String, Object> entreeMap : file) {
            EntreeFile entree = new EntreeFile();
            entree.setRang(((Number) entreeMap.get("rang")).intValue());
            entree.setLouageId(String.valueOf(entreeMap.get("louage_id")));
            entree.setImmatriculation(String.valueOf(entreeMap.get("immatriculation")));
            entree.setEtat(EtatLouage.fromValue(String.valueOf(entreeMap.get("etat"))));
            entree.setPlacesLibres(((Number) entreeMap.get("places_libres")).intValue());
            entree.setPlacesOccupees(((Number) entreeMap.get("places_occupees")).intValue());
            entree.setCapacite(((Number) entreeMap.get("capacite")).intValue());
            ordre.getFile().add(entree);
        }
        return ordre;
    }

    public EstimationAttente estimation(StatistiqueService.Estimation source) {
        EstimationAttente estimation = new EstimationAttente();
        estimation.setLouageId(source.louageId());
        estimation.setDestination(source.destination());
        estimation.setPlacesManquantes(source.placesManquantes());
        estimation.setTauxArriveeParHeure(source.tauxArriveeParHeure());
        estimation.setMinutesEstimees(source.minutesEstimees());
        estimation.setMinutesMin(source.minutesMin());
        estimation.setMinutesMax(source.minutesMax());
        estimation.setQualite(QualiteEstimation.fromValue(source.qualite()));
        estimation.setMethode(source.methode());
        estimation.setObservations(source.observations());
        estimation.setExplication(source.explication());
        return estimation;
    }

    // ------------------------------------------------------------------ //
    // Référentiel
    // ------------------------------------------------------------------ //
    public Chauffeur chauffeur(Map<String, Object> ligne) {
        Chauffeur chauffeur = new Chauffeur();
        chauffeur.setId(((Number) ligne.get("id")).intValue());
        chauffeur.setNom(String.valueOf(ligne.get("nom")));
        chauffeur.setTelephone(String.valueOf(ligne.get("telephone")));
        chauffeur.setNumeroPermis(String.valueOf(ligne.get("numero_permis")));
        chauffeur.setActif(estVrai(ligne.get("actif")));
        return chauffeur;
    }

    public Vehicule vehicule(Map<String, Object> ligne) {
        Vehicule vehicule = new Vehicule();
        vehicule.setId(((Number) ligne.get("id")).intValue());
        vehicule.setImmatriculation(String.valueOf(ligne.get("immatriculation")));
        vehicule.setModele(String.valueOf(ligne.get("modele")));
        vehicule.setCapacite(((Number) ligne.get("capacite")).intValue());
        vehicule.setChauffeurId(ligne.get("chauffeur_id") == null ? null
                : ((Number) ligne.get("chauffeur_id")).intValue());
        vehicule.setChauffeurNom(ligne.get("chauffeur_nom") == null ? null
                : String.valueOf(ligne.get("chauffeur_nom")));
        vehicule.setActif(estVrai(ligne.get("actif")));
        return vehicule;
    }

    public Destination destination(Map<String, Object> ligne) {
        Destination destination = new Destination();
        destination.setId(((Number) ligne.get("id")).intValue());
        destination.setVille(String.valueOf(ligne.get("ville")));
        destination.setDistanceKm(((Number) ligne.get("distance_km")).doubleValue());
        destination.setDureeMinutes(((Number) ligne.get("duree_minutes")).intValue());
        destination.setTarifDt(montant(((Number) ligne.get("tarif_dt")).doubleValue()));
        destination.setActif(estVrai(ligne.get("actif")));
        return destination;
    }

    public Passager passager(Map<String, Object> ligne) {
        Passager passager = new Passager();
        passager.setId(((Number) ligne.get("id")).intValue());
        passager.setLouageId(String.valueOf(ligne.get("louage_id")));
        passager.setNom(String.valueOf(ligne.get("nom")));
        passager.setNbPlaces(((Number) ligne.get("nb_places")).intValue());
        passager.setOrigine(String.valueOf(ligne.get("origine")));
        passager.setEnregistreLe(date(String.valueOf(ligne.get("enregistre_le"))));
        return passager;
    }

    public EtatHorloge horloge(Map<String, Object> etat) {
        EtatHorloge horloge = new EtatHorloge();
        horloge.setMode(String.valueOf(etat.get("mode")));
        horloge.setVitesse(((Number) etat.get("vitesse")).doubleValue());
        horloge.setMaintenant(date(String.valueOf(etat.get("maintenant"))));
        horloge.setReferenceSimulee(etat.get("reference_simulee") == null ? null
                : date(String.valueOf(etat.get("reference_simulee"))));
        return horloge;
    }

    private static boolean estVrai(Object valeur) {
        if (valeur instanceof Boolean booleen) {
            return booleen;
        }
        return valeur instanceof Number nombre && nombre.intValue() != 0;
    }
}
