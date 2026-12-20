package tn.louageconnect.gafsa;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.scheduling.annotation.EnableScheduling;

import tn.louageconnect.gafsa.config.ParametresStation;

/**
 * Station de louage de Gafsa : fournisseur de services Web SOAP.
 *
 * <p>Application autonome. Elle gère sa propre base de données ({@code gafsa.db})
 * et reste pleinement utilisable lorsque la plateforme LouageConnect est
 * arrêtée. Elle n'a aucune dépendance vers le code de la station de Sfax.</p>
 *
 * <ul>
 *   <li>Services SOAP : {@code http://localhost:8081/ws}</li>
 *   <li>WSDL : {@code http://localhost:8081/ws/station.wsdl}</li>
 *   <li>XSD : {@code http://localhost:8081/ws/station-gafsa.xsd}</li>
 *   <li>Façade JSON de l'interface agent : {@code http://localhost:8081/agent/**}</li>
 * </ul>
 */
@SpringBootApplication
@EnableScheduling
@EnableConfigurationProperties(ParametresStation.class)
public class GafsaApplication {

    public static void main(String[] args) {
        SpringApplication.run(GafsaApplication.class, args);
    }
}
