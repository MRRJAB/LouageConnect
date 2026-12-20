package tn.louageconnect.gafsa.ws;

import java.util.Iterator;
import java.util.Map;
import java.util.Optional;

import javax.xml.namespace.QName;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.oxm.jaxb.Jaxb2Marshaller;
import org.springframework.ws.context.MessageContext;
import org.springframework.ws.server.EndpointInterceptor;
import org.springframework.ws.soap.SoapHeader;
import org.springframework.ws.soap.SoapHeaderElement;
import org.springframework.ws.soap.SoapMessage;

import tn.louageconnect.gafsa.domain.ErreurMetier;
import tn.louageconnect.gafsa.service.SecuriteService;
import tn.louageconnect.gafsa.ws.contrat.Authentification;

/**
 * Authentification interservices portée par le SOAP Header.
 *
 * <p>Le consommateur place dans l'en-tête SOAP un élément
 * {@code <st:Authentification>} contenant soit la clé de service de la
 * plateforme partenaire, soit un jeton d'agent de la station. L'absence
 * d'en-tête ou une valeur invalide produit un SOAP Fault.</p>
 */
public class AuthentificationInterceptor implements EndpointInterceptor {

    private static final Logger JOURNAL = LoggerFactory.getLogger(AuthentificationInterceptor.class);
    private static final String NAMESPACE = "http://louageconnect.tn/station/gafsa";
    private static final QName EN_TETE = new QName(NAMESPACE, "Authentification");

    private final SecuriteService securite;
    private final Jaxb2Marshaller marshaller;

    public AuthentificationInterceptor(SecuriteService securite, Jaxb2Marshaller marshaller) {
        this.securite = securite;
        this.marshaller = marshaller;
    }

    @Override
    public boolean handleRequest(MessageContext messageContext, Object endpoint) {
        Authentification entete = lireEnTete(messageContext);
        if (entete == null) {
            throw ErreurMetier.nonAuthentifie(
                    "En-tête SOAP d'authentification absent : placez un élément "
                            + "<Authentification> dans le SOAP Header avec une clé de service "
                            + "ou un jeton d'agent.");
        }
        String correlationId = entete.getCorrelationId();
        String cle = entete.getCleService();
        if (cle != null && !cle.isBlank()) {
            if (securite.cleAdminValide(cle)) {
                ContexteAppel.definir(new ContexteAppel(
                        "administration", SecuriteService.ROLE_ADMIN, correlationId));
                return true;
            }
            if (securite.cleServiceValide(cle)) {
                ContexteAppel.definir(new ContexteAppel(
                        "louage-connect", SecuriteService.ROLE_SERVICE, correlationId));
                return true;
            }
            JOURNAL.warn("Clé de service invalide rejetée (valeur masquée : {}).",
                    SecuriteService.masquer(cle));
            throw ErreurMetier.nonAuthentifie("Clé de service invalide.");
        }
        String jeton = entete.getJeton();
        if (jeton != null && !jeton.isBlank()) {
            Optional<Map<String, Object>> charge = securite.decoderJeton(jeton);
            if (charge.isEmpty()) {
                throw ErreurMetier.nonAuthentifie("Jeton d'agent invalide ou expiré.");
            }
            ContexteAppel.definir(new ContexteAppel(
                    String.valueOf(charge.get().get("sub")),
                    String.valueOf(charge.get().get("role")),
                    correlationId));
            return true;
        }
        throw ErreurMetier.nonAuthentifie(
                "En-tête SOAP d'authentification incomplet : « cleService » ou « jeton » requis.");
    }

    private Authentification lireEnTete(MessageContext messageContext) {
        if (!(messageContext.getRequest() instanceof SoapMessage message)) {
            return null;
        }
        SoapHeader header = message.getSoapHeader();
        if (header == null) {
            return null;
        }
        Iterator<SoapHeaderElement> elements = header.examineAllHeaderElements();
        while (elements.hasNext()) {
            SoapHeaderElement element = elements.next();
            if (EN_TETE.equals(element.getName())) {
                Object objet = marshaller.unmarshal(element.getSource());
                if (objet instanceof Authentification authentification) {
                    return authentification;
                }
            }
        }
        return null;
    }

    @Override
    public boolean handleResponse(MessageContext messageContext, Object endpoint) {
        return true;
    }

    @Override
    public boolean handleFault(MessageContext messageContext, Object endpoint) {
        return true;
    }

    @Override
    public void afterCompletion(MessageContext messageContext, Object endpoint, Exception ex) {
        ContexteAppel.effacer();
    }
}
