package tn.louageconnect.gafsa.config;

import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;

import javax.sql.DataSource;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.io.ClassPathResource;
import org.springframework.jdbc.datasource.init.DataSourceInitializer;
import org.springframework.jdbc.datasource.init.ResourceDatabasePopulator;

import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;

import tn.louageconnect.gafsa.domain.ErreurMetier;

/**
 * Base de données indépendante de la station (SQLite).
 *
 * <p>Choix techniques :</p>
 * <ul>
 *   <li>{@code journal_mode=WAL} : lectures concurrentes sans blocage ;</li>
 *   <li>{@code transaction_mode=IMMEDIATE} : toute transaction en écriture prend
 *       le verrou dès son ouverture, ce qui sérialise les écritures et rend la
 *       réservation simultanée de la dernière place réellement sûre ;</li>
 *   <li>{@code busy_timeout} : les transactions concurrentes attendent au lieu
 *       d'échouer immédiatement ;</li>
 *   <li>{@code foreign_keys=true} : intégrité référentielle active.</li>
 * </ul>
 */
@Configuration
public class ConfigurationBase {

    private static final Logger JOURNAL = LoggerFactory.getLogger(ConfigurationBase.class);

    @Bean
    public DataSource dataSource(ParametresStation parametres) {
        Path chemin = Paths.get(parametres.getCheminBase()).toAbsolutePath().normalize();
        try {
            Files.createDirectories(chemin.getParent());
        } catch (Exception exception) {
            throw new ErreurMetier("BASE_INACCESSIBLE",
                    "Impossible de créer le dossier de la base : " + chemin.getParent(), false);
        }
        String url = "jdbc:sqlite:" + chemin.toString().replace('\\', '/')
                + "?journal_mode=WAL"
                + "&busy_timeout=15000"
                + "&foreign_keys=true"
                + "&transaction_mode=IMMEDIATE"
                + "&synchronous=NORMAL";
        JOURNAL.info("Base de données de la station : {}", chemin);

        HikariConfig configuration = new HikariConfig();
        configuration.setJdbcUrl(url);
        configuration.setDriverClassName("org.sqlite.JDBC");
        configuration.setMaximumPoolSize(5);
        configuration.setMinimumIdle(1);
        configuration.setPoolName("gafsa-pool");
        configuration.setAutoCommit(true);
        configuration.setConnectionTestQuery("SELECT 1");
        return new HikariDataSource(configuration);
    }

    @Bean
    public DataSourceInitializer initialisationSchema(DataSource dataSource) {
        ResourceDatabasePopulator peupleur = new ResourceDatabasePopulator();
        peupleur.addScript(new ClassPathResource("db/schema.sql"));
        peupleur.setContinueOnError(false);
        peupleur.setSeparator(";");
        DataSourceInitializer initialiseur = new DataSourceInitializer();
        initialiseur.setDataSource(dataSource);
        initialiseur.setDatabasePopulator(peupleur);
        return initialiseur;
    }
}
