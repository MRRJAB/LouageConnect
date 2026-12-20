package tn.louageconnect.gafsa.config;

import java.util.List;

import org.springframework.boot.web.servlet.ServletRegistrationBean;
import org.springframework.context.ApplicationContext;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.Ordered;
import org.springframework.core.io.ClassPathResource;
import org.springframework.oxm.jaxb.Jaxb2Marshaller;
import org.springframework.ws.config.annotation.EnableWs;
import org.springframework.ws.config.annotation.WsConfigurerAdapter;
import org.springframework.ws.server.EndpointInterceptor;
import org.springframework.ws.soap.server.endpoint.interceptor.PayloadValidatingInterceptor;
import org.springframework.ws.transport.http.MessageDispatcherServlet;
import org.springframework.ws.wsdl.wsdl11.DefaultWsdl11Definition;
import org.springframework.xml.xsd.SimpleXsdSchema;
import org.springframework.xml.xsd.XsdSchema;

import tn.louageconnect.gafsa.service.SecuriteService;
import tn.louageconnect.gafsa.ws.AuthentificationInterceptor;
import tn.louageconnect.gafsa.ws.GestionnaireFaultSoap;

/**
 * Exposition des services Web SOAP (Spring Web Services), approche contract-first.
 *
 * <p>Ressources publiées :</p>
 * <ul>
 *   <li>{@code POST http://localhost:8081/ws} — point d'accès SOAP ;</li>
 *   <li>{@code GET  http://localhost:8081/ws/station.wsdl} — WSDL généré à partir
 *       du schéma (opérations, messages, paramètres, réponses, adresse du
 *       service) ; l'adresse du service est réécrite d'après la requête ;</li>
 *   <li>{@code GET  http://localhost:8081/ws/station-gafsa.xsd} — schéma XSD,
 *       également utilisé pour la validation des messages entrants et sortants
 *       et pour la génération des classes Java.</li>
 * </ul>
 */
@EnableWs
@Configuration
public class ConfigurationServicesWeb extends WsConfigurerAdapter {

    private static final String NAMESPACE = "http://louageconnect.tn/station/gafsa";

    private final SecuriteService securite;

    public ConfigurationServicesWeb(SecuriteService securite) {
        this.securite = securite;
    }

    @Bean
    public ServletRegistrationBean<MessageDispatcherServlet> servletMessages(
            ApplicationContext contexte) {
        MessageDispatcherServlet servlet = new MessageDispatcherServlet();
        servlet.setApplicationContext(contexte);
        servlet.setTransformWsdlLocations(true);
        servlet.setTransformSchemaLocations(true);
        ServletRegistrationBean<MessageDispatcherServlet> enregistrement =
                new ServletRegistrationBean<>(servlet, "/ws/*");
        enregistrement.setName("services-soap");
        return enregistrement;
    }

    /** Schéma XSD : contrat de données, servi sur /ws/station-gafsa.xsd. */
    @Bean(name = "station-gafsa")
    public XsdSchema schemaStation() {
        return new SimpleXsdSchema(new ClassPathResource("xsd/station.xsd"));
    }

    /** WSDL : contrat de service, servi sur /ws/station.wsdl. */
    @Bean(name = "station")
    public DefaultWsdl11Definition definitionWsdl(XsdSchema schemaStation) {
        DefaultWsdl11Definition definition = new DefaultWsdl11Definition();
        definition.setPortTypeName("StationGafsaPort");
        definition.setServiceName("StationGafsaService");
        definition.setLocationUri("/ws");
        definition.setTargetNamespace(NAMESPACE);
        definition.setSchema(schemaStation);
        definition.setRequestSuffix("Request");
        definition.setResponseSuffix("Response");
        // Le contrat ne publie que la liaison réellement servie. La pile SAAJ
        // utilisée ici est instanciée pour une seule version du protocole :
        // son mode « dynamique » sait lire les deux versions mais ne sait pas
        // créer de réponse, et Spring-WS en a besoin. Annoncer une liaison
        // SOAP 1.2 inutilisable tromperait les consommateurs — un client qui
        // la choisirait recevrait une erreur interne. La liaison SOAP 1.1 est
        // donc la seule déclarée, et elle fonctionne.
        definition.setCreateSoap11Binding(true);
        definition.setCreateSoap12Binding(false);
        return definition;
    }

    @Bean
    public Jaxb2Marshaller marshaller() {
        Jaxb2Marshaller marshaller = new Jaxb2Marshaller();
        marshaller.setContextPath("tn.louageconnect.gafsa.ws.contrat");
        marshaller.setMarshallerProperties(java.util.Map.of(
                jakarta.xml.bind.Marshaller.JAXB_ENCODING, "UTF-8",
                jakarta.xml.bind.Marshaller.JAXB_FORMATTED_OUTPUT, Boolean.FALSE));
        return marshaller;
    }

    /** Validation des messages SOAP entrants et sortants contre le XSD. */
    @Bean
    public PayloadValidatingInterceptor interceptorValidation(XsdSchema schemaStation) {
        PayloadValidatingInterceptor interceptor = new PayloadValidatingInterceptor();
        interceptor.setXsdSchema(schemaStation);
        interceptor.setValidateRequest(true);
        interceptor.setValidateResponse(true);
        interceptor.setAddValidationErrorDetail(true);
        interceptor.setFaultStringOrReason(
                "Le message SOAP ne respecte pas le contrat XSD de la station.");
        return interceptor;
    }

    @Bean
    public AuthentificationInterceptor interceptorAuthentification(Jaxb2Marshaller marshaller) {
        return new AuthentificationInterceptor(securite, marshaller);
    }

    @Override
    public void addInterceptors(List<EndpointInterceptor> interceptors) {
        // L'authentification s'applique avant la validation du contenu.
        interceptors.add(interceptorAuthentification(marshaller()));
        interceptors.add(interceptorValidation(schemaStation()));
    }

    /** Résolution des erreurs en SOAP Fault. */
    @Bean
    public GestionnaireFaultSoap gestionnaireFaultSoap(Jaxb2Marshaller marshaller) {
        GestionnaireFaultSoap gestionnaire = new GestionnaireFaultSoap(marshaller);
        gestionnaire.setOrder(Ordered.HIGHEST_PRECEDENCE);
        return gestionnaire;
    }
}
