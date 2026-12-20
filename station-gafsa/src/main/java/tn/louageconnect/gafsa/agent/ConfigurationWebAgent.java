package tn.louageconnect.gafsa.agent;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Optional;

import org.springframework.context.annotation.Configuration;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.servlet.HandlerInterceptor;
import org.springframework.web.servlet.config.annotation.CorsRegistry;
import org.springframework.web.servlet.config.annotation.InterceptorRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import tn.louageconnect.gafsa.config.ParametresStation;
import tn.louageconnect.gafsa.domain.ErreurMetier;
import tn.louageconnect.gafsa.service.SecuriteService;
import tn.louageconnect.gafsa.ws.ContexteAppel;

/**
 * Configuration de la façade HTTP/JSON destinée à l'interface agent.
 *
 * <p>Cette façade n'est pas un substitut aux services SOAP : LouageConnect
 * consomme exclusivement le contrat SOAP. Elle existe pour que le navigateur de
 * l'agent n'ait pas à construire d'enveloppes SOAP, tout en s'appuyant sur
 * exactement la même couche métier.</p>
 */
@Configuration
public class ConfigurationWebAgent implements WebMvcConfigurer {

    private final SecuriteService securite;
    private final ParametresStation parametres;

    public ConfigurationWebAgent(SecuriteService securite, ParametresStation parametres) {
        this.securite = securite;
        this.parametres = parametres;
    }

    @Override
    public void addCorsMappings(CorsRegistry registry) {
        registry.addMapping("/agent/**")
                .allowedOrigins(parametres.getCorsOrigines().toArray(String[]::new))
                .allowedMethods("GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS")
                .allowedHeaders("Authorization", "Content-Type", "X-API-Key", "Idempotency-Key")
                .allowCredentials(false)
                .maxAge(3600);
    }

    @Override
    public void addInterceptors(InterceptorRegistry registry) {
        registry.addInterceptor(new InterceptorAgent(securite))
                .addPathPatterns("/agent/**")
                .excludePathPatterns("/agent/auth/token", "/agent/sante", "/agent/contrat");
    }

    /** Authentification des appels de la façade agent. */
    static class InterceptorAgent implements HandlerInterceptor {

        private final SecuriteService securite;

        InterceptorAgent(SecuriteService securite) {
            this.securite = securite;
        }

        @Override
        public boolean preHandle(HttpServletRequest requete, HttpServletResponse reponse,
                                 Object handler) {
            if ("OPTIONS".equalsIgnoreCase(requete.getMethod())) {
                return true;
            }
            String cle = requete.getHeader("X-API-Key");
            if (cle != null && !cle.isBlank()) {
                if (securite.cleAdminValide(cle)) {
                    ContexteAppel.definir(new ContexteAppel(
                            "administration", SecuriteService.ROLE_ADMIN, null));
                    return true;
                }
                if (securite.cleServiceValide(cle)) {
                    ContexteAppel.definir(new ContexteAppel(
                            "louage-connect", SecuriteService.ROLE_SERVICE, null));
                    return true;
                }
                throw ErreurMetier.nonAuthentifie("Clé invalide.");
            }
            String entete = requete.getHeader("Authorization");
            if (entete != null && entete.toLowerCase().startsWith("bearer ")) {
                Optional<Map<String, Object>> charge =
                        securite.decoderJeton(entete.substring(7).trim());
                if (charge.isPresent()) {
                    ContexteAppel.definir(new ContexteAppel(
                            String.valueOf(charge.get().get("sub")),
                            String.valueOf(charge.get().get("role")), null));
                    return true;
                }
                throw ErreurMetier.nonAuthentifie("Jeton d'agent invalide ou expiré.");
            }
            throw ErreurMetier.nonAuthentifie(
                    "Authentification requise : jeton d'agent (Authorization: Bearer) "
                            + "ou clé de service (X-API-Key).");
        }

        @Override
        public void afterCompletion(HttpServletRequest requete, HttpServletResponse reponse,
                                    Object handler, Exception exception) {
            ContexteAppel.effacer();
        }
    }

    /** Format d'erreur JSON homogène avec celui de la station de Sfax. */
    @RestControllerAdvice
    static class GestionnaireErreursJson {

        @ExceptionHandler(ErreurMetier.class)
        public ResponseEntity<Map<String, Object>> metier(ErreurMetier erreur) {
            HttpStatus statut = switch (erreur.getCode()) {
                case "RESSOURCE_INTROUVABLE" -> HttpStatus.NOT_FOUND;
                case "REQUETE_INVALIDE" -> HttpStatus.BAD_REQUEST;
                case "NON_AUTHENTIFIE" -> HttpStatus.UNAUTHORIZED;
                case "ACCES_REFUSE" -> HttpStatus.FORBIDDEN;
                case "ERREUR_INTERNE" -> HttpStatus.INTERNAL_SERVER_ERROR;
                default -> HttpStatus.CONFLICT;
            };
            return ResponseEntity.status(statut).body(corps(
                    erreur.getCode(), erreur.getMessage(), erreur.getDetails()));
        }

        @ExceptionHandler(MethodArgumentNotValidException.class)
        public ResponseEntity<Map<String, Object>> validation(
                MethodArgumentNotValidException exception) {
            Map<String, Object> details = new LinkedHashMap<>();
            exception.getBindingResult().getFieldErrors().forEach(erreur ->
                    details.put(erreur.getField(), erreur.getDefaultMessage()));
            return ResponseEntity.unprocessableEntity().body(corps("VALIDATION_ECHOUEE",
                    "Les données transmises sont invalides.", details));
        }

        @ExceptionHandler(Exception.class)
        public ResponseEntity<Map<String, Object>> interne(Exception exception) {
            return ResponseEntity.internalServerError().body(corps("ERREUR_INTERNE",
                    "Erreur interne de la station : " + exception.getClass().getSimpleName(),
                    Map.of()));
        }

        private static Map<String, Object> corps(String code, String message,
                                                  Map<String, Object> details) {
            Map<String, Object> erreur = new LinkedHashMap<>();
            erreur.put("code", code);
            erreur.put("message", message);
            erreur.put("details", details == null ? Map.of() : details);
            return Map.of("erreur", erreur);
        }
    }
}
