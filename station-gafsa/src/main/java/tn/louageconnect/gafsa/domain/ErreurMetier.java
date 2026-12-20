package tn.louageconnect.gafsa.domain;

import java.util.LinkedHashMap;
import java.util.Map;

/**
 * Erreur fonctionnelle de la station.
 *
 * <p>Elle est traduite en SOAP Fault (côté services SOAP) ou en réponse JSON
 * d'erreur (côté façade agent), en conservant un code stable exploitable par
 * les consommateurs.</p>
 */
public class ErreurMetier extends RuntimeException {

    private static final long serialVersionUID = 1L;

    private final String code;
    private final boolean fauteClient;
    private final Map<String, Object> details = new LinkedHashMap<>();

    public ErreurMetier(String code, String message) {
        this(code, message, true);
    }

    public ErreurMetier(String code, String message, boolean fauteClient) {
        super(message);
        this.code = code;
        this.fauteClient = fauteClient;
    }

    public ErreurMetier avec(String cle, Object valeur) {
        this.details.put(cle, valeur);
        return this;
    }

    public String getCode() {
        return code;
    }

    public boolean isFauteClient() {
        return fauteClient;
    }

    public Map<String, Object> getDetails() {
        return details;
    }

    /** Représentation textuelle des détails, placée dans le SOAP Fault. */
    public String detailsTexte() {
        if (details.isEmpty()) {
            return null;
        }
        StringBuilder texte = new StringBuilder();
        details.forEach((cle, valeur) -> {
            if (texte.length() > 0) {
                texte.append("; ");
            }
            texte.append(cle).append('=').append(valeur);
        });
        return texte.toString();
    }

    public static ErreurMetier introuvable(String message) {
        return new ErreurMetier("RESSOURCE_INTROUVABLE", message);
    }

    public static ErreurMetier invalide(String message) {
        return new ErreurMetier("REQUETE_INVALIDE", message);
    }

    public static ErreurMetier nonAuthentifie(String message) {
        return new ErreurMetier("NON_AUTHENTIFIE", message);
    }

    public static ErreurMetier accesRefuse(String message) {
        return new ErreurMetier("ACCES_REFUSE", message);
    }
}
