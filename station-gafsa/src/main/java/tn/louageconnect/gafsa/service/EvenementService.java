package tn.louageconnect.gafsa.service;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Deque;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;

import com.fasterxml.jackson.databind.ObjectMapper;

import tn.louageconnect.gafsa.config.ParametresStation;
import tn.louageconnect.gafsa.domain.Horloge;
import tn.louageconnect.gafsa.domain.TypeEvenement;
import tn.louageconnect.gafsa.repository.StationRepository;

/**
 * File d'attente sortante d'événements métier (« transactional outbox »).
 *
 * <p>L'événement est inséré dans la même transaction que le fait métier qui le
 * produit : il ne peut donc exister ni événement sans fait, ni fait sans
 * événement. Une tâche planifiée les transmet ensuite par Webhook HTTP à
 * LouageConnect, avec identifiant unique (déduplication côté récepteur),
 * nombre de tentatives limité et report progressif.</p>
 *
 * <p>Si LouageConnect est arrêté, les événements s'accumulent et la station
 * continue de fonctionner : son autonomie n'est pas remise en cause.</p>
 */
@Service
public class EvenementService {

    private static final Logger JOURNAL = LoggerFactory.getLogger(EvenementService.class);
    private static final int MAX_JOURNAL_LOCAL = 300;

    private final StationRepository depot;
    private final ParametresStation parametres;
    private final Horloge horloge;
    private final ObjectMapper json = new ObjectMapper();
    /**
     * Client HTTP des webhooks, fixé en HTTP/1.1.
     *
     * <p>Par défaut, le client Java tente une montée en HTTP/2 en clair (h2c)
     * en ajoutant les en-têtes {@code Connection: Upgrade} et
     * {@code HTTP2-Settings}. Le serveur de la plateforme ne parle que
     * HTTP/1.1 et rejette cette négociation par un 400, ce qui ferait échouer
     * toutes les livraisons. On annonce donc la version réellement parlée.</p>
     */
    private final HttpClient client = HttpClient.newBuilder()
            .version(HttpClient.Version.HTTP_1_1)
            .connectTimeout(Duration.ofSeconds(3)).build();
    private final Deque<Map<String, Object>> journalLocal = new ArrayDeque<>();
    private volatile int echecsConsecutifs = 0;
    private volatile long prochaineTentativeMillis = 0L;

    public EvenementService(StationRepository depot, ParametresStation parametres, Horloge horloge) {
        this.depot = depot;
        this.parametres = parametres;
        this.horloge = horloge;
    }

    /** Enregistre un événement dans l'outbox (transaction courante). */
    public String publier(TypeEvenement type, Map<String, Object> donnees, String correlationId) {
        String eventId = UUID.randomUUID().toString();
        Map<String, Object> enveloppe = new LinkedHashMap<>();
        enveloppe.put("event_id", eventId);
        enveloppe.put("type", type.name());
        enveloppe.put("station_id", parametres.getId());
        enveloppe.put("protocole", "SOAP");
        enveloppe.put("horodatage", horloge.iso());
        enveloppe.put("correlation_id", correlationId);
        enveloppe.put("donnees", donnees);
        try {
            String charge = json.writeValueAsString(enveloppe);
            depot.jdbc().update("""
                    INSERT INTO evenements (event_id, type, payload, correlation_id, cree_le)
                    VALUES (?,?,?,?,?)
                    """, eventId, type.name(), charge, correlationId, horloge.iso());
            synchronized (journalLocal) {
                journalLocal.addFirst(enveloppe);
                while (journalLocal.size() > MAX_JOURNAL_LOCAL) {
                    journalLocal.removeLast();
                }
            }
        } catch (Exception exception) {
            JOURNAL.warn("Événement {} non sérialisable : {}", type, exception.getMessage());
        }
        return eventId;
    }

    public List<Map<String, Object>> journalLocal(int limite) {
        synchronized (journalLocal) {
            return new ArrayList<>(journalLocal.stream().limit(limite).toList());
        }
    }

    public int nombreEnAttente() {
        return depot.compter("SELECT COUNT(*) FROM evenements WHERE envoye = 0");
    }

    public boolean rejouer(String eventId) {
        return depot.jdbc().update(
                "UPDATE evenements SET envoye = 0, tentatives = 0 WHERE event_id = ?",
                eventId) > 0;
    }

    /**
     * Remet en file les événements dont les tentatives sont épuisées.
     *
     * <p>Les tentatives sont volontairement bornées : une station ne doit pas
     * marteler indéfiniment un destinataire en panne. Quand la cause de
     * l'échec est levée, il faut donc un geste d'exploitation pour relancer
     * ces livraisons — c'est ce que fait cette opération.</p>
     *
     * @return le nombre d'événements remis en file
     */
    public int rejouerEpuises() {
        return depot.jdbc().update(
                "UPDATE evenements SET tentatives = 0 WHERE envoye = 0 AND tentatives >= ?",
                parametres.getWebhookTentativesMax());
    }

    /** Transmission périodique des événements en attente. */
    @Scheduled(fixedDelay = 2000, initialDelay = 3000)
    public void transmettre() {
        if (!parametres.isWebhookActif()) {
            return;
        }
        if (System.currentTimeMillis() < prochaineTentativeMillis) {
            return;
        }
        List<Map<String, Object>> enAttente = depot.jdbc().queryForList("""
                SELECT id, event_id, payload, correlation_id FROM evenements
                WHERE envoye = 0 AND tentatives < ?
                ORDER BY id LIMIT 50
                """, parametres.getWebhookTentativesMax());
        if (enAttente.isEmpty()) {
            echecsConsecutifs = 0;
            return;
        }
        boolean auMoinsUnSucces = false;
        for (Map<String, Object> ligne : enAttente) {
            if (envoyer(ligne)) {
                auMoinsUnSucces = true;
            }
        }
        if (auMoinsUnSucces) {
            echecsConsecutifs = 0;
            prochaineTentativeMillis = 0;
        } else {
            echecsConsecutifs = Math.min(echecsConsecutifs + 1, 5);
            long report = 2000L * (long) Math.pow(2, echecsConsecutifs);
            prochaineTentativeMillis = System.currentTimeMillis() + report;
        }
    }

    private boolean envoyer(Map<String, Object> ligne) {
        long id = ((Number) ligne.get("id")).longValue();
        String eventId = (String) ligne.get("event_id");
        String charge = (String) ligne.get("payload");
        String correlationId = (String) ligne.get("correlation_id");
        try {
            HttpRequest requete = HttpRequest.newBuilder(URI.create(parametres.getWebhookUrl()))
                    .timeout(Duration.ofSeconds(5))
                    .header("Content-Type", "application/json; charset=utf-8")
                    .header("X-API-Key", parametres.getWebhookCle())
                    .header("X-Event-Id", eventId)
                    .header("X-Station-Id", parametres.getId())
                    .header("X-Correlation-Id", correlationId == null ? "" : correlationId)
                    .POST(HttpRequest.BodyPublishers.ofString(charge, StandardCharsets.UTF_8))
                    .build();
            HttpResponse<String> reponse = client.send(requete,
                    HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
            if (reponse.statusCode() < 400) {
                depot.jdbc().update("""
                        UPDATE evenements SET envoye = 1, tentatives = tentatives + 1,
                               derniere_tentative_le = ?, derniere_erreur = NULL
                        WHERE id = ?
                        """, horloge.iso(), id);
                return true;
            }
            marquerEchec(id, "HTTP " + reponse.statusCode());
        } catch (InterruptedException exception) {
            Thread.currentThread().interrupt();
            marquerEchec(id, "interrompu");
        } catch (Exception exception) {
            marquerEchec(id, exception.getClass().getSimpleName());
        }
        return false;
    }

    private void marquerEchec(long id, String erreur) {
        depot.jdbc().update("""
                UPDATE evenements SET tentatives = tentatives + 1,
                       derniere_tentative_le = ?, derniere_erreur = ?
                WHERE id = ?
                """, horloge.iso(), erreur, id);
    }
}
