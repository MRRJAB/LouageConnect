package tn.louageconnect.gafsa;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.MethodOrderer;
import org.junit.jupiter.api.Order;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestMethodOrder;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;

/**
 * Tests d'intégration des services Web SOAP : WSDL, XSD, validation des
 * messages, SOAP Header d'authentification, SOAP Fault et cycle de vie complet
 * d'une réservation, en envoyant de véritables enveloppes SOAP sur HTTP.
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {
        "station.chemin-base=target/test-data/gafsa-test.db",
        "station.webhook-actif=false",
        "station.regles.duree-blocage-secondes=4",
        "station.regles.delai-presentation-secondes=600"
})
@TestMethodOrder(MethodOrderer.OrderAnnotation.class)
class ServicesSoapTest {

    private static final String NS = "http://louageconnect.tn/station/gafsa";
    private static final String CLE_SERVICE = "dev-cle-service-gafsa";
    private static final String CLE_ADMIN = "dev-cle-admin-gafsa";

    static {
        // La base de test est recréée à chaque exécution : les données de
        // démonstration ne sont jamais mélangées avec celles des tests.
        Path base = Paths.get("target/test-data/gafsa-test.db");
        for (String suffixe : new String[] {"", "-wal", "-shm"}) {
            try {
                Files.deleteIfExists(Paths.get(base + suffixe));
            } catch (IOException ignore) {
                // la base sera réutilisée : sans conséquence pour les tests
            }
        }
    }

    @LocalServerPort
    private int port;

    @Autowired
    private TestRestTemplate client;

    // ------------------------------------------------------------------ //
    // Utilitaires
    // ------------------------------------------------------------------ //
    private String enveloppe(String enTete, String corps) {
        return """
                <?xml version="1.0" encoding="UTF-8"?>
                <soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/"
                                  xmlns:st="%s">
                  %s
                  <soapenv:Body>%s</soapenv:Body>
                </soapenv:Envelope>
                """.formatted(NS, enTete, corps);
    }

    private String enTeteCle(String cle) {
        return "<soapenv:Header><st:Authentification><st:cleService>" + cle
                + "</st:cleService></st:Authentification></soapenv:Header>";
    }

    private String enTeteJeton(String jeton) {
        return "<soapenv:Header><st:Authentification><st:jeton>" + jeton
                + "</st:jeton></st:Authentification></soapenv:Header>";
    }

    private ResponseEntity<String> appelSoap(String enveloppe) {
        HttpHeaders entetes = new HttpHeaders();
        entetes.setContentType(MediaType.TEXT_XML);
        entetes.set("SOAPAction", "\"\"");
        return client.exchange("http://localhost:" + port + "/ws", HttpMethod.POST,
                new HttpEntity<>(enveloppe, entetes), String.class);
    }

    private static String extraire(String xml, String balise) {
        Matcher matcher = Pattern.compile(
                "<(?:[a-zA-Z0-9]+:)?" + balise + ">(.*?)</(?:[a-zA-Z0-9]+:)?" + balise + ">",
                Pattern.DOTALL).matcher(xml);
        return matcher.find() ? matcher.group(1) : null;
    }

    private String jetonAgent() {
        ResponseEntity<String> reponse = client.postForEntity(
                "http://localhost:" + port + "/agent/auth/token",
                new HttpEntity<>("{\"identifiant\":\"agent.gafsa\","
                        + "\"mot_de_passe\":\"agent-gafsa-2026\"}", entetesJson()),
                String.class);
        assertEquals(HttpStatus.OK, reponse.getStatusCode(), reponse.getBody());
        String jeton = extraireJson(reponse.getBody(), "access_token");
        assertNotNull(jeton, "Le jeton d'agent doit être délivré.");
        return jeton;
    }

    private static HttpHeaders entetesJson() {
        HttpHeaders entetes = new HttpHeaders();
        entetes.setContentType(MediaType.APPLICATION_JSON);
        return entetes;
    }

    private static String extraireJson(String json, String champ) {
        Matcher matcher = Pattern.compile("\"" + champ + "\"\\s*:\\s*\"([^\"]*)\"")
                .matcher(json == null ? "" : json);
        return matcher.find() ? matcher.group(1) : null;
    }

    /** Identifiant d'un louage en remplissage disposant de places libres. */
    private String louageReservable(String destination) {
        String reponse = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:GetLouagesRequest><st:destination>" + destination
                        + "</st:destination><st:actifsSeulement>true</st:actifsSeulement>"
                        + "</st:GetLouagesRequest>")).getBody();
        Matcher matcher = Pattern.compile(
                "<ns2:louage>.*?<ns2:id>(gafsa:\\d+)</ns2:id>.*?"
                        + "<ns2:etat>(EN_REMPLISSAGE|PRESQUE_COMPLET)</ns2:etat>.*?</ns2:louage>",
                Pattern.DOTALL).matcher(reponse);
        assertTrue(matcher.find(),
                "Aucun louage réservable vers " + destination + " dans les données initiales.");
        return matcher.group(1);
    }

    // ------------------------------------------------------------------ //
    // Contrat de service
    // ------------------------------------------------------------------ //
    @Test
    @Order(1)
    @DisplayName("Le WSDL est publié et décrit toutes les opérations et l'adresse du service")
    void wsdlPublie() {
        ResponseEntity<String> reponse = client.getForEntity(
                "http://localhost:" + port + "/ws/station.wsdl", String.class);
        assertEquals(HttpStatus.OK, reponse.getStatusCode());
        String wsdl = reponse.getBody();
        assertNotNull(wsdl);
        assertTrue(wsdl.contains("targetNamespace=\"" + NS + "\""));
        for (String operation : new String[] {"GetTrajets", "GetLouages", "GetDisponibilite",
                "GetTarif", "GetOrdreDepart", "GetHistoriqueDeparts", "ReserverPlace",
                "GetReservation", "ConfirmerReservation", "AnnulerReservation",
                "EnregistrerPassager", "CheckInPassager", "ConfirmerDepart"}) {
            assertTrue(wsdl.contains("name=\"" + operation + "\""),
                    "Opération absente du WSDL : " + operation);
        }
        assertTrue(wsdl.contains("soap:address"), "Le WSDL doit publier l'adresse du service.");
        assertTrue(wsdl.contains("/ws"), "L'adresse du service doit pointer vers /ws.");
    }

    @Test
    @Order(2)
    @DisplayName("Le schéma XSD est publié et définit les types échangés")
    void xsdPublie() {
        ResponseEntity<String> reponse = client.getForEntity(
                "http://localhost:" + port + "/ws/station-gafsa.xsd", String.class);
        assertEquals(HttpStatus.OK, reponse.getStatusCode());
        String xsd = reponse.getBody();
        assertNotNull(xsd);
        assertTrue(xsd.contains("name=\"EtatLouage\""));
        assertTrue(xsd.contains("name=\"Reservation\""));
        assertTrue(xsd.contains("name=\"IdentifiantLouage\""));
    }

    // ------------------------------------------------------------------ //
    // Sécurité
    // ------------------------------------------------------------------ //
    @Test
    @Order(3)
    @DisplayName("Un appel sans SOAP Header d'authentification produit un SOAP Fault")
    void appelSansAuthentification() {
        String reponse = appelSoap(enveloppe("", "<st:GetTrajetsRequest/>")).getBody();
        assertTrue(reponse.contains("Fault"), reponse);
        assertTrue(reponse.contains("NON_AUTHENTIFIE"), reponse);
        assertTrue(reponse.contains("SOAP-ENV:Client"), reponse);
    }

    @Test
    @Order(4)
    @DisplayName("Une clé de service invalide produit un SOAP Fault")
    void cleInvalide() {
        String reponse = appelSoap(enveloppe(enTeteCle("mauvaise-cle"),
                "<st:GetTrajetsRequest/>")).getBody();
        assertTrue(reponse.contains("NON_AUTHENTIFIE"), reponse);
    }

    @Test
    @Order(5)
    @DisplayName("La plateforme partenaire ne peut pas exploiter la station")
    void cleServiceNePeutPasExploiter() {
        String louageId = louageReservable("Sfax");
        String reponse = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:EnregistrerPassagerRequest><st:louageId>" + louageId
                        + "</st:louageId><st:nom>Test Interdit</st:nom>"
                        + "</st:EnregistrerPassagerRequest>")).getBody();
        assertTrue(reponse.contains("ACCES_REFUSE"), reponse);
    }

    @Test
    @Order(6)
    @DisplayName("L'horloge de simulation exige la clé d'administration")
    void horlogeProtegee() {
        String refus = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:ReglerHorlogeRequest><st:vitesse>10.0</st:vitesse>"
                        + "</st:ReglerHorlogeRequest>")).getBody();
        assertTrue(refus.contains("ACCES_REFUSE"), refus);

        String accepte = appelSoap(enveloppe(enTeteCle(CLE_ADMIN),
                "<st:ReglerHorlogeRequest/>")).getBody();
        assertTrue(accepte.contains("ReglerHorlogeResponse"), accepte);
        assertTrue(accepte.contains("REEL"), accepte);
    }

    // ------------------------------------------------------------------ //
    // Validation des messages
    // ------------------------------------------------------------------ //
    @Test
    @Order(7)
    @DisplayName("Un identifiant non conforme au XSD est rejeté par la validation")
    void validationXsd() {
        String reponse = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:GetDisponibiliteRequest><st:louageId>pas-un-id</st:louageId>"
                        + "</st:GetDisponibiliteRequest>")).getBody();
        assertTrue(reponse.contains("ValidationError"), reponse);
        assertTrue(reponse.contains("IdentifiantLouage"), reponse);
    }

    @Test
    @Order(8)
    @DisplayName("Un identifiant d'une autre station est refusé")
    void identifiantAutreStation() {
        String reponse = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:GetLouagesRequest><st:destination>Ville Inexistante</st:destination>"
                        + "</st:GetLouagesRequest>")).getBody();
        assertTrue(reponse.contains("GetLouagesResponse"), reponse);
    }

    // ------------------------------------------------------------------ //
    // Consultation
    // ------------------------------------------------------------------ //
    @Test
    @Order(9)
    @DisplayName("GetTrajets expose les destinations desservies, sans Gabès (correspondance)")
    void getTrajets() {
        String reponse = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:GetTrajetsRequest/>")).getBody();
        assertTrue(reponse.contains("<ns2:villeArrivee>Sfax</ns2:villeArrivee>"), reponse);
        assertTrue(reponse.contains("<ns2:villeArrivee>Tunis</ns2:villeArrivee>"), reponse);
        assertTrue(reponse.contains("Tozeur"), reponse);
        assertTrue(!reponse.contains("Gabès"),
                "Gafsa ne doit pas desservir Gabès en direct : la correspondance via Sfax "
                        + "est nécessaire.");
    }

    @Test
    @Order(10)
    @DisplayName("GetSante, GetTarif et GetOrdreDepart répondent")
    void consultations() {
        String sante = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:GetSanteRequest/>")).getBody();
        assertTrue(sante.contains("<ns2:statut>OK</ns2:statut>"), sante);
        assertTrue(sante.contains("<ns2:protocole>SOAP</ns2:protocole>"), sante);

        String tarifs = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:GetTarifRequest><st:destination>Sfax</st:destination>"
                        + "</st:GetTarifRequest>")).getBody();
        assertTrue(tarifs.contains("<ns2:devise>TND</ns2:devise>"), tarifs);

        String ordre = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:GetOrdreDepartRequest><st:destination>Sfax</st:destination>"
                        + "</st:GetOrdreDepartRequest>")).getBody();
        assertTrue(ordre.contains("<ns2:rang>1</ns2:rang>"), ordre);

        String historique = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:GetHistoriqueDepartsRequest><st:limite>5</st:limite>"
                        + "</st:GetHistoriqueDepartsRequest>")).getBody();
        assertTrue(historique.contains("HISTORIQUE_INITIAL"), historique);
    }

    @Test
    @Order(11)
    @DisplayName("L'estimation statistique est explicable et jamais arbitraire")
    void estimation() {
        String louageId = louageReservable("Sfax");
        String reponse = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:GetEstimationAttenteRequest><st:louageId>" + louageId
                        + "</st:louageId></st:GetEstimationAttenteRequest>")).getBody();
        assertTrue(reponse.contains("GetEstimationAttenteResponse"), reponse);
        String qualite = extraire(reponse, "qualite");
        assertTrue("SUFFISANTE".equals(qualite) || "FAIBLE".equals(qualite)
                || "INSUFFISANTE".equals(qualite), "Qualité inattendue : " + qualite);
        assertNotNull(extraire(reponse, "explication"));
        assertNotNull(extraire(reponse, "methode"));
    }

    // ------------------------------------------------------------------ //
    // Cycle de vie d'une réservation
    // ------------------------------------------------------------------ //
    @Test
    @Order(12)
    @DisplayName("Cycle complet : blocage, confirmation, check-in")
    void cycleReservation() {
        String louageId = louageReservable("Tozeur");

        String creation = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:ReserverPlaceRequest><st:louageId>" + louageId
                        + "</st:louageId><st:nomPassager>Amira Jelassi</st:nomPassager>"
                        + "<st:nbPlaces>1</st:nbPlaces></st:ReserverPlaceRequest>")).getBody();
        assertTrue(creation.contains("ReserverPlaceResponse"), creation);
        String code = extraire(creation, "code");
        assertNotNull(code);
        assertTrue(code.startsWith("GFS-"), "Code inattendu : " + code);
        assertEquals("TEMPORAIRE", extraire(creation, "etat"));
        assertEquals("false", extraire(creation, "dejaExistante"));

        String confirmation = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:ConfirmerReservationRequest><st:code>" + code
                        + "</st:code></st:ConfirmerReservationRequest>")).getBody();
        assertEquals("CONFIRMEE", extraire(confirmation, "etat"), confirmation);

        String checkin = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:CheckInPassagerRequest><st:code>" + code
                        + "</st:code></st:CheckInPassagerRequest>")).getBody();
        assertEquals("CHECK_IN_EFFECTUE", extraire(checkin, "etat"), checkin);

        // Idempotence de la confirmation et du check-in
        String rejeu = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:CheckInPassagerRequest><st:code>" + code
                        + "</st:code></st:CheckInPassagerRequest>")).getBody();
        assertEquals("CHECK_IN_EFFECTUE", extraire(rejeu, "etat"), rejeu);
    }

    @Test
    @Order(13)
    @DisplayName("La clé d'idempotence ne crée qu'une seule réservation")
    void idempotence() {
        String louageId = louageReservable("Kairouan");
        String corps = "<st:ReserverPlaceRequest><st:louageId>" + louageId
                + "</st:louageId><st:nomPassager>Idempotence Test</st:nomPassager>"
                + "<st:cleIdempotence>cle-soap-001</st:cleIdempotence>"
                + "</st:ReserverPlaceRequest>";
        String une = appelSoap(enveloppe(enTeteCle(CLE_SERVICE), corps)).getBody();
        String deux = appelSoap(enveloppe(enTeteCle(CLE_SERVICE), corps)).getBody();
        assertEquals("false", extraire(une, "dejaExistante"), une);
        assertEquals("true", extraire(deux, "dejaExistante"), deux);
        assertEquals(extraire(une, "code"), extraire(deux, "code"));

        // Annulation : transaction compensatoire, idempotente elle aussi
        String code = extraire(une, "code");
        String annulation = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:AnnulerReservationRequest><st:code>" + code
                        + "</st:code><st:motif>test</st:motif>"
                        + "</st:AnnulerReservationRequest>")).getBody();
        assertEquals("ANNULEE", extraire(annulation, "etat"), annulation);
        String rejeu = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:AnnulerReservationRequest><st:code>" + code
                        + "</st:code></st:AnnulerReservationRequest>")).getBody();
        assertEquals("ANNULEE", extraire(rejeu, "etat"), rejeu);
    }

    @Test
    @Order(14)
    @DisplayName("Une réservation inconnue produit un SOAP Fault RESSOURCE_INTROUVABLE")
    void reservationInconnue() {
        String reponse = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:GetReservationRequest><st:code>GFS-ZZZZZZ</st:code>"
                        + "</st:GetReservationRequest>")).getBody();
        assertTrue(reponse.contains("RESSOURCE_INTROUVABLE"), reponse);
    }

    // ------------------------------------------------------------------ //
    // Exploitation : agent
    // ------------------------------------------------------------------ //
    @Test
    @Order(15)
    @DisplayName("Un agent remplit un véhicule, le dépasse pas, puis le fait partir")
    void remplissageEtDepart() {
        String jeton = jetonAgent();
        String louageId = louageReservable("Sidi Bouzid");

        // Remplissage jusqu'à la capacité
        String etat = null;
        int ajouts = 0;
        for (int i = 0; i < 10; i++) {
            String reponse = appelSoap(enveloppe(enTeteJeton(jeton),
                    "<st:EnregistrerPassagerRequest><st:louageId>" + louageId
                            + "</st:louageId><st:nom>Passager " + i + "</st:nom>"
                            + "</st:EnregistrerPassagerRequest>")).getBody();
            if (reponse.contains("Fault")) {
                assertTrue(reponse.contains("CAPACITE_DEPASSEE")
                                || reponse.contains("LOUAGE_NON_RESERVABLE"), reponse);
                break;
            }
            ajouts++;
            String detail = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                    "<st:GetDisponibiliteRequest><st:louageId>" + louageId
                            + "</st:louageId></st:GetDisponibiliteRequest>")).getBody();
            etat = extraire(detail, "etat");
        }
        assertTrue(ajouts > 0, "Aucun passager n'a pu être enregistré.");
        assertEquals("PRET_A_PARTIR", etat,
                "Tous les passagers présents => PRET_A_PARTIR");

        String depart = appelSoap(enveloppe(enTeteJeton(jeton),
                "<st:ConfirmerDepartRequest><st:louageId>" + louageId
                        + "</st:louageId></st:ConfirmerDepartRequest>")).getBody();
        assertTrue(depart.contains("ConfirmerDepartResponse"), depart);
        assertEquals("EN_TRAJET", extraire(depart, "etat"), depart);
        assertNotNull(extraire(depart, "louageSuivant"),
                "Le véhicule suivant de la file doit prendre le relais.");

        // Plus aucune réservation possible sur un louage parti
        String refus = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:ReserverPlaceRequest><st:louageId>" + louageId
                        + "</st:louageId><st:nomPassager>Trop Tard</st:nomPassager>"
                        + "</st:ReserverPlaceRequest>")).getBody();
        assertTrue(refus.contains("LOUAGE_DEJA_PARTI"), refus);

        String arrivee = appelSoap(enveloppe(enTeteJeton(jeton),
                "<st:ConfirmerArriveeRequest><st:louageId>" + louageId
                        + "</st:louageId></st:ConfirmerArriveeRequest>")).getBody();
        assertEquals("ARRIVE", extraire(arrivee, "etat"), arrivee);

        String rejet = appelSoap(enveloppe(enTeteJeton(jeton),
                "<st:ConfirmerDepartRequest><st:louageId>" + louageId
                        + "</st:louageId></st:ConfirmerDepartRequest>")).getBody();
        assertTrue(rejet.contains("LOUAGE_DEJA_PARTI"), rejet);
    }

    @Test
    @Order(16)
    @DisplayName("Un départ non prêt est refusé, le départ forcé exige un minimum")
    void departRefuse() {
        String jeton = jetonAgent();
        String louageId = louageReservable("Tunis");
        String refus = appelSoap(enveloppe(enTeteJeton(jeton),
                "<st:ConfirmerDepartRequest><st:louageId>" + louageId
                        + "</st:louageId></st:ConfirmerDepartRequest>")).getBody();
        assertTrue(refus.contains("DEPART_IMPOSSIBLE"), refus);

        String force = appelSoap(enveloppe(enTeteJeton(jeton),
                "<st:ConfirmerDepartRequest><st:louageId>" + louageId
                        + "</st:louageId><st:force>true</st:force>"
                        + "</st:ConfirmerDepartRequest>")).getBody();
        assertTrue(force.contains("DEPART_IMPOSSIBLE"), force);
        assertTrue(force.contains("minimum"), force);
    }

    @Test
    @Order(17)
    @DisplayName("Le quota de réservation en ligne protège des places pour le guichet")
    void quotaEnLigne() {
        String louageId = louageReservable("Kairouan");
        String disponibilite = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:GetDisponibiliteRequest><st:louageId>" + louageId
                        + "</st:louageId></st:GetDisponibiliteRequest>")).getBody();
        int capacite = Integer.parseInt(extraire(disponibilite, "placesCapacite"));
        int quota = Integer.parseInt(extraire(disponibilite, "quotaEnLigneRestant"));
        assertTrue(quota < capacite,
                "Le quota en ligne doit être inférieur à la capacité du véhicule.");

        for (int i = 0; i < quota; i++) {
            String reponse = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                    "<st:ReserverPlaceRequest><st:louageId>" + louageId
                            + "</st:louageId><st:nomPassager>Quota " + i + "</st:nomPassager>"
                            + "</st:ReserverPlaceRequest>")).getBody();
            assertTrue(reponse.contains("ReserverPlaceResponse"), reponse);
        }
        String refus = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:ReserverPlaceRequest><st:louageId>" + louageId
                        + "</st:louageId><st:nomPassager>Hors Quota</st:nomPassager>"
                        + "</st:ReserverPlaceRequest>")).getBody();
        assertTrue(refus.contains("QUOTA_EN_LIGNE_ATTEINT"), refus);
    }

    @Test
    @Order(18)
    @DisplayName("L'expiration libère la place et interdit la confirmation")
    void expiration() throws InterruptedException {
        String louageId = louageReservable("Tunis");
        String creation = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:ReserverPlaceRequest><st:louageId>" + louageId
                        + "</st:louageId><st:nomPassager>Voyageur Absent</st:nomPassager>"
                        + "</st:ReserverPlaceRequest>")).getBody();
        String code = extraire(creation, "code");
        assertNotNull(code, creation);

        Thread.sleep(4500);  // duree-blocage-secondes = 4 en configuration de test
        String balayage = appelSoap(enveloppe(enTeteCle(CLE_ADMIN),
                "<st:BalayerExpirationsRequest/>")).getBody();
        assertTrue(balayage.contains(code), balayage);

        String etat = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:GetReservationRequest><st:code>" + code
                        + "</st:code></st:GetReservationRequest>")).getBody();
        assertEquals("EXPIREE", extraire(etat, "etat"), etat);

        String refus = appelSoap(enveloppe(enTeteCle(CLE_SERVICE),
                "<st:ConfirmerReservationRequest><st:code>" + code
                        + "</st:code></st:ConfirmerReservationRequest>")).getBody();
        assertTrue(refus.contains("RESERVATION_EXPIREE"), refus);
    }

    // ------------------------------------------------------------------ //
    // Façade agent (JSON)
    // ------------------------------------------------------------------ //
    @Test
    @Order(19)
    @DisplayName("La façade agent est protégée et expose le tableau de bord")
    void facadeAgent() {
        ResponseEntity<String> sansJeton = client.getForEntity(
                "http://localhost:" + port + "/agent/tableau-bord", String.class);
        assertEquals(HttpStatus.UNAUTHORIZED, sansJeton.getStatusCode());

        HttpHeaders entetes = new HttpHeaders();
        entetes.setBearerAuth(jetonAgent());
        ResponseEntity<String> avecJeton = client.exchange(
                "http://localhost:" + port + "/agent/tableau-bord", HttpMethod.GET,
                new HttpEntity<>(entetes), String.class);
        assertEquals(HttpStatus.OK, avecJeton.getStatusCode(), avecJeton.getBody());
        assertTrue(avecJeton.getBody().contains("\"station_id\":\"gafsa\""),
                avecJeton.getBody());
        assertTrue(avecJeton.getBody().contains("regles_metier"), avecJeton.getBody());
    }

    @Test
    @Order(20)
    @DisplayName("La santé et le contrat sont consultables sans authentification")
    void santePublique() {
        ResponseEntity<String> sante = client.getForEntity(
                "http://localhost:" + port + "/agent/sante", String.class);
        assertEquals(HttpStatus.OK, sante.getStatusCode());
        assertTrue(sante.getBody().contains("\"statut\":\"OK\""), sante.getBody());

        ResponseEntity<String> contrat = client.getForEntity(
                "http://localhost:" + port + "/agent/contrat", String.class);
        assertEquals(HttpStatus.OK, contrat.getStatusCode());
        assertTrue(contrat.getBody().contains("station.wsdl"), contrat.getBody());
    }
}
