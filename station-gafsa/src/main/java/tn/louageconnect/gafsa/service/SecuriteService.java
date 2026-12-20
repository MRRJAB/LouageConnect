package tn.louageconnect.gafsa.service;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.time.Instant;
import java.util.Base64;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Optional;

import javax.crypto.Mac;
import javax.crypto.SecretKeyFactory;
import javax.crypto.spec.PBEKeySpec;
import javax.crypto.spec.SecretKeySpec;

import org.springframework.stereotype.Service;

import com.fasterxml.jackson.databind.ObjectMapper;

import tn.louageconnect.gafsa.config.ParametresStation;
import tn.louageconnect.gafsa.domain.ErreurMetier;

/**
 * Sécurité de la station de Gafsa.
 *
 * <ul>
 *   <li>mots de passe : PBKDF2-HMAC-SHA256, 240 000 itérations, sel aléatoire
 *       (même format que la station de Sfax, sans dépendance commune) ;</li>
 *   <li>agents : JWT HS256 signé, portant le rôle et l'identifiant de station ;</li>
 *   <li>plateforme partenaire : clé de service transmise dans le SOAP Header
 *       (ou l'en-tête HTTP {@code X-API-Key} pour la façade agent) ;</li>
 *   <li>administration : clé d'administration distincte.</li>
 * </ul>
 */
@Service
public class SecuriteService {

    public static final String ROLE_AGENT = "AGENT_GAFSA";
    public static final String ROLE_ADMIN = "ADMIN_TECHNIQUE";
    public static final String ROLE_SERVICE = "SERVICE_PARTENAIRE";

    private static final int ITERATIONS = 240_000;
    private static final int LONGUEUR_CLE = 256;
    private static final String ALPHABET_CODE = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";

    private final ParametresStation parametres;
    private final SecureRandom aleatoire = new SecureRandom();
    private final ObjectMapper json = new ObjectMapper();

    public SecuriteService(ParametresStation parametres) {
        this.parametres = parametres;
    }

    // ------------------------------------------------------------------ //
    // Mots de passe
    // ------------------------------------------------------------------ //
    public String hacherMotDePasse(String motDePasse) {
        byte[] sel = new byte[16];
        aleatoire.nextBytes(sel);
        byte[] empreinte = pbkdf2(motDePasse, sel, ITERATIONS);
        return "pbkdf2_sha256$" + ITERATIONS + "$"
                + Base64.getEncoder().encodeToString(sel) + "$"
                + Base64.getEncoder().encodeToString(empreinte);
    }

    public boolean verifierMotDePasse(String motDePasse, String stocke) {
        try {
            String[] parties = stocke.split("\\$");
            if (parties.length != 4 || !"pbkdf2_sha256".equals(parties[0])) {
                return false;
            }
            byte[] sel = Base64.getDecoder().decode(parties[2]);
            byte[] attendu = Base64.getDecoder().decode(parties[3]);
            byte[] calcule = pbkdf2(motDePasse, sel, Integer.parseInt(parties[1]));
            return MessageDigest.isEqual(attendu, calcule);
        } catch (Exception exception) {
            return false;
        }
    }

    private byte[] pbkdf2(String motDePasse, byte[] sel, int iterations) {
        try {
            PBEKeySpec specification = new PBEKeySpec(
                    motDePasse.toCharArray(), sel, iterations, LONGUEUR_CLE);
            return SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256")
                    .generateSecret(specification).getEncoded();
        } catch (Exception exception) {
            throw new ErreurMetier("ERREUR_INTERNE", "Hachage du mot de passe impossible.", false);
        }
    }

    // ------------------------------------------------------------------ //
    // Jetons JWT (HS256)
    // ------------------------------------------------------------------ //
    public String creerJeton(String identifiant, String role, String nomComplet) {
        long maintenant = Instant.now().getEpochSecond();
        long expiration = maintenant + parametres.getJwtDureeMinutes() * 60L;
        Map<String, Object> entete = new LinkedHashMap<>();
        entete.put("alg", "HS256");
        entete.put("typ", "JWT");
        Map<String, Object> charge = new LinkedHashMap<>();
        charge.put("sub", identifiant);
        charge.put("role", role);
        charge.put("nom", nomComplet);
        charge.put("station", parametres.getId());
        charge.put("iat", maintenant);
        charge.put("exp", expiration);
        try {
            String partieEntete = base64Url(json.writeValueAsBytes(entete));
            String partieCharge = base64Url(json.writeValueAsBytes(charge));
            String aSigner = partieEntete + "." + partieCharge;
            return aSigner + "." + base64Url(signer(aSigner));
        } catch (Exception exception) {
            throw new ErreurMetier("ERREUR_INTERNE", "Création du jeton impossible.", false);
        }
    }

    public long dureeJetonSecondes() {
        return parametres.getJwtDureeMinutes() * 60L;
    }

    @SuppressWarnings("unchecked")
    public Optional<Map<String, Object>> decoderJeton(String jeton) {
        if (jeton == null || jeton.isBlank()) {
            return Optional.empty();
        }
        String[] parties = jeton.split("\\.");
        if (parties.length != 3) {
            return Optional.empty();
        }
        try {
            byte[] signatureAttendue = signer(parties[0] + "." + parties[1]);
            byte[] signatureFournie = Base64.getUrlDecoder().decode(parties[2]);
            if (!MessageDigest.isEqual(signatureAttendue, signatureFournie)) {
                return Optional.empty();
            }
            Map<String, Object> charge = json.readValue(
                    Base64.getUrlDecoder().decode(parties[1]), Map.class);
            Number expiration = (Number) charge.get("exp");
            if (expiration == null || expiration.longValue() < Instant.now().getEpochSecond()) {
                return Optional.empty();
            }
            if (!parametres.getId().equals(charge.get("station"))) {
                return Optional.empty();
            }
            return Optional.of(charge);
        } catch (Exception exception) {
            return Optional.empty();
        }
    }

    private byte[] signer(String donnees) throws Exception {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(
                parametres.getJwtSecret().getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
        return mac.doFinal(donnees.getBytes(StandardCharsets.UTF_8));
    }

    private String base64Url(byte[] donnees) {
        return Base64.getUrlEncoder().withoutPadding().encodeToString(donnees);
    }

    // ------------------------------------------------------------------ //
    // Clés de service
    // ------------------------------------------------------------------ //
    public boolean cleServiceValide(String cle) {
        return cle != null && MessageDigest.isEqual(
                cle.getBytes(StandardCharsets.UTF_8),
                parametres.getCleService().getBytes(StandardCharsets.UTF_8));
    }

    public boolean cleAdminValide(String cle) {
        return cle != null && MessageDigest.isEqual(
                cle.getBytes(StandardCharsets.UTF_8),
                parametres.getCleAdmin().getBytes(StandardCharsets.UTF_8));
    }

    // ------------------------------------------------------------------ //
    // Codes de réservation
    // ------------------------------------------------------------------ //
    public String nouveauCodeReservation() {
        StringBuilder corps = new StringBuilder("GFS-");
        for (int i = 0; i < 6; i++) {
            corps.append(ALPHABET_CODE.charAt(aleatoire.nextInt(ALPHABET_CODE.length())));
        }
        return corps.toString();
    }

    /** Masquage utilisé dans les journaux : aucune donnée sensible en clair. */
    public static String masquer(String valeur) {
        if (valeur == null || valeur.length() <= 2) {
            return valeur == null ? null : "**";
        }
        return valeur.substring(0, 2) + "*".repeat(valeur.length() - 2);
    }
}
