package tn.louageconnect.gafsa.ws;

import tn.louageconnect.gafsa.domain.ErreurMetier;
import tn.louageconnect.gafsa.service.SecuriteService;

/**
 * Identité de l'appelant d'une opération SOAP, établie par
 * {@link AuthentificationInterceptor} à partir du SOAP Header.
 *
 * <p>L'authentification est faite par l'intercepteur, l'autorisation par
 * l'endpoint : chaque opération déclare explicitement le rôle qu'elle exige.</p>
 */
public record ContexteAppel(String identite, String role, String correlationId) {

    private static final ThreadLocal<ContexteAppel> COURANT = new ThreadLocal<>();

    public static void definir(ContexteAppel contexte) {
        COURANT.set(contexte);
    }

    public static void effacer() {
        COURANT.remove();
    }

    public static ContexteAppel courant() {
        ContexteAppel contexte = COURANT.get();
        if (contexte == null) {
            throw ErreurMetier.nonAuthentifie(
                    "Aucune identité : l'en-tête SOAP d'authentification est requis.");
        }
        return contexte;
    }

    public boolean estAgent() {
        return SecuriteService.ROLE_AGENT.equals(role) || SecuriteService.ROLE_ADMIN.equals(role);
    }

    public boolean estAdmin() {
        return SecuriteService.ROLE_ADMIN.equals(role);
    }

    /** Opérations d'exploitation de la station : agent de CETTE station ou administrateur. */
    public ContexteAppel exigerAgent(String operation) {
        if (!estAgent()) {
            throw ErreurMetier.accesRefuse("L'opération " + operation
                    + " est réservée aux agents de la station (rôle actuel : " + role + ").");
        }
        return this;
    }

    /** Opérations d'administration et de simulation. */
    public ContexteAppel exigerAdmin(String operation) {
        if (!estAdmin()) {
            throw ErreurMetier.accesRefuse("L'opération " + operation
                    + " exige la clé d'administration de la station (rôle actuel : "
                    + role + ").");
        }
        return this;
    }
}
