package tn.louageconnect.gafsa.ws;

import java.util.Locale;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.oxm.jaxb.Jaxb2Marshaller;
import org.springframework.ws.soap.SoapFault;
import org.springframework.ws.soap.SoapFaultDetail;
import org.springframework.ws.soap.server.endpoint.SoapFaultDefinition;
import org.springframework.ws.soap.server.endpoint.SoapFaultMappingExceptionResolver;

import tn.louageconnect.gafsa.domain.ErreurMetier;

/**
 * Traduction des erreurs en SOAP Fault.
 *
 * <ul>
 *   <li>erreur fonctionnelle (données, état, autorisation) : faute « Client » —
 *       le consommateur doit corriger sa demande ;</li>
 *   <li>erreur technique : faute « Server » ;</li>
 *   <li>le détail de la faute porte un code stable, un message en français et
 *       les paramètres utiles, exploitables par l'adaptateur SOAP de
 *       LouageConnect.</li>
 * </ul>
 */
public class GestionnaireFaultSoap extends SoapFaultMappingExceptionResolver {

    private static final Logger JOURNAL = LoggerFactory.getLogger(GestionnaireFaultSoap.class);

    private final Jaxb2Marshaller marshaller;

    public GestionnaireFaultSoap(Jaxb2Marshaller marshaller) {
        this.marshaller = marshaller;
    }

    @Override
    protected SoapFaultDefinition getFaultDefinition(Object endpoint, Exception exception) {
        SoapFaultDefinition definition = new SoapFaultDefinition();
        definition.setLocale(Locale.FRENCH);
        if (exception instanceof ErreurMetier erreur) {
            definition.setFaultCode(erreur.isFauteClient()
                    ? SoapFaultDefinition.CLIENT : SoapFaultDefinition.SERVER);
            definition.setFaultStringOrReason(erreur.getMessage());
            return definition;
        }
        if (exception instanceof IllegalArgumentException) {
            definition.setFaultCode(SoapFaultDefinition.CLIENT);
            definition.setFaultStringOrReason(exception.getMessage());
            return definition;
        }
        definition.setFaultCode(SoapFaultDefinition.SERVER);
        definition.setFaultStringOrReason(
                "Erreur interne de la station : " + exception.getClass().getSimpleName());
        return definition;
    }

    @Override
    protected void customizeFault(Object endpoint, Exception exception, SoapFault fault) {
        tn.louageconnect.gafsa.ws.contrat.ErreurMetier contenu =
                new tn.louageconnect.gafsa.ws.contrat.ErreurMetier();
        if (exception instanceof ErreurMetier erreur) {
            contenu.setCode(erreur.getCode());
            contenu.setMessage(erreur.getMessage());
            contenu.setDetails(erreur.detailsTexte());
        } else if (exception instanceof IllegalArgumentException) {
            contenu.setCode("REQUETE_INVALIDE");
            contenu.setMessage(exception.getMessage());
        } else {
            contenu.setCode("ERREUR_INTERNE");
            contenu.setMessage("Erreur interne de la station.");
            JOURNAL.error("Erreur non fonctionnelle lors d'un appel SOAP", exception);
        }
        try {
            // Le type est annoté @XmlRootElement : il porte lui-même le nom
            // « ErreurMetier » du schéma, inutile d'ajouter un élément parent.
            SoapFaultDetail detail = fault.addFaultDetail();
            marshaller.marshal(contenu, detail.getResult());
        } catch (RuntimeException autre) {
            JOURNAL.warn("Détail de SOAP Fault non sérialisable : {}", autre.getMessage());
        }
    }
}
