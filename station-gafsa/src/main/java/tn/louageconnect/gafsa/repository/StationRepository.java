package tn.louageconnect.gafsa.repository;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Optional;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.stereotype.Repository;

import tn.louageconnect.gafsa.domain.LigneLouage;
import tn.louageconnect.gafsa.domain.LigneReservation;

/**
 * Accès aux données de la station de Gafsa.
 *
 * <p>Toutes les requêtes sont paramétrées : aucune concaténation de valeur
 * utilisateur n'entre dans le SQL (protection contre les injections). Les
 * seuls fragments concaténés sont des noms de colonnes issus d'énumérations
 * internes.</p>
 */
@Repository
public class StationRepository {

    private static final String SELECT_LOUAGE = """
            SELECT l.id, l.vehicule_id, l.destination_id, l.etat, l.position_file, l.capacite,
                   l.places_bloquees, l.places_reservees, l.places_occupees,
                   l.cree_le, l.remplissage_debut_le, l.depart_le, l.arrivee_le,
                   v.immatriculation, v.modele, c.nom AS chauffeur_nom,
                   d.ville AS destination, d.tarif_dt, d.duree_minutes, d.distance_km
            FROM louages l
            JOIN vehicules v    ON v.id = l.vehicule_id
            JOIN destinations d ON d.id = l.destination_id
            LEFT JOIN chauffeurs c ON c.id = v.chauffeur_id
            """;

    private static final String SELECT_RESERVATION = """
            SELECT r.id, r.code, r.louage_id, r.nom_passager, r.telephone, r.nb_places,
                   r.etat, r.source, r.cle_idempotence, r.correlation_id, r.cree_le,
                   r.expire_le, r.confirme_le, r.checkin_le, r.cloture_le, r.motif,
                   d.ville AS destination, d.tarif_dt, l.capacite
            FROM reservations r
            JOIN louages l      ON l.id = r.louage_id
            JOIN destinations d ON d.id = l.destination_id
            """;

    private final RowMapper<LigneLouage> mappeurLouage = (rs, n) -> new LigneLouage(
            rs.getLong("id"), rs.getInt("vehicule_id"), rs.getInt("destination_id"),
            rs.getString("etat"), rs.getInt("position_file"), rs.getInt("capacite"),
            rs.getInt("places_bloquees"), rs.getInt("places_reservees"),
            rs.getInt("places_occupees"), rs.getString("cree_le"),
            rs.getString("remplissage_debut_le"), rs.getString("depart_le"),
            rs.getString("arrivee_le"), rs.getString("immatriculation"),
            rs.getString("modele"), rs.getString("chauffeur_nom"),
            rs.getString("destination"), rs.getDouble("tarif_dt"),
            rs.getInt("duree_minutes"), rs.getDouble("distance_km"));

    private final RowMapper<LigneReservation> mappeurReservation = (rs, n) -> new LigneReservation(
            rs.getLong("id"), rs.getString("code"), rs.getLong("louage_id"),
            rs.getString("nom_passager"), rs.getString("telephone"), rs.getInt("nb_places"),
            rs.getString("etat"), rs.getString("source"), rs.getString("cle_idempotence"),
            rs.getString("correlation_id"), rs.getString("cree_le"), rs.getString("expire_le"),
            rs.getString("confirme_le"), rs.getString("checkin_le"), rs.getString("cloture_le"),
            rs.getString("motif"), rs.getString("destination"), rs.getDouble("tarif_dt"),
            rs.getInt("capacite"));

    private final JdbcTemplate jdbc;

    public StationRepository(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    public JdbcTemplate jdbc() {
        return jdbc;
    }

    // ----------------------------------------------------------------- //
    // Référentiel
    // ----------------------------------------------------------------- //
    public List<Map<String, Object>> destinations(boolean activesSeulement) {
        String sql = "SELECT * FROM destinations"
                + (activesSeulement ? " WHERE actif = 1" : "") + " ORDER BY ville";
        return jdbc.queryForList(sql);
    }

    public Optional<Map<String, Object>> destinationParId(int id) {
        return jdbc.queryForList("SELECT * FROM destinations WHERE id = ?", id)
                .stream().findFirst();
    }

    public Optional<Map<String, Object>> destinationParVille(String ville) {
        return jdbc.queryForList(
                "SELECT * FROM destinations WHERE lower(ville) = lower(?)", ville.trim())
                .stream().findFirst();
    }

    public List<Map<String, Object>> chauffeurs() {
        return jdbc.queryForList("SELECT * FROM chauffeurs ORDER BY nom");
    }

    public Optional<Map<String, Object>> chauffeurParId(int id) {
        return jdbc.queryForList("SELECT * FROM chauffeurs WHERE id = ?", id)
                .stream().findFirst();
    }

    public List<Map<String, Object>> vehicules() {
        return jdbc.queryForList("""
                SELECT v.*, c.nom AS chauffeur_nom
                FROM vehicules v LEFT JOIN chauffeurs c ON c.id = v.chauffeur_id
                ORDER BY v.immatriculation
                """);
    }

    public Optional<Map<String, Object>> vehiculeParId(int id) {
        return jdbc.queryForList("""
                SELECT v.*, c.nom AS chauffeur_nom
                FROM vehicules v LEFT JOIN chauffeurs c ON c.id = v.chauffeur_id
                WHERE v.id = ?
                """, id).stream().findFirst();
    }

    // ----------------------------------------------------------------- //
    // Louages
    // ----------------------------------------------------------------- //
    public Optional<LigneLouage> louage(long id) {
        return jdbc.query(SELECT_LOUAGE + " WHERE l.id = ?", mappeurLouage, id)
                .stream().findFirst();
    }

    public List<LigneLouage> louages(String destination, String etat, boolean actifsSeulement) {
        StringBuilder sql = new StringBuilder(SELECT_LOUAGE);
        List<Object> parametres = new ArrayList<>();
        List<String> clauses = new ArrayList<>();
        if (destination != null && !destination.isBlank()) {
            clauses.add("lower(d.ville) = lower(?)");
            parametres.add(destination.trim());
        }
        if (etat != null && !etat.isBlank()) {
            clauses.add("l.etat = ?");
            parametres.add(etat);
        }
        if (actifsSeulement) {
            clauses.add("l.etat NOT IN ('EN_TRAJET','ARRIVE','INDISPONIBLE')");
        }
        if (!clauses.isEmpty()) {
            sql.append(" WHERE ").append(String.join(" AND ", clauses));
        }
        sql.append(" ORDER BY d.ville, l.position_file, l.id");
        return jdbc.query(sql.toString(), mappeurLouage, parametres.toArray());
    }

    public Optional<Long> louageActifDuVehicule(int vehiculeId) {
        return jdbc.queryForList("""
                SELECT id FROM louages WHERE vehicule_id = ?
                  AND etat NOT IN ('EN_TRAJET','ARRIVE','INDISPONIBLE')
                """, Long.class, vehiculeId).stream().findFirst();
    }

    public Optional<Long> louageEnRemplissage(int destinationId) {
        return jdbc.queryForList("""
                SELECT id FROM louages WHERE destination_id = ?
                  AND etat IN ('EN_REMPLISSAGE','PRESQUE_COMPLET','COMPLET','PRET_A_PARTIR')
                ORDER BY position_file LIMIT 1
                """, Long.class, destinationId).stream().findFirst();
    }

    public Optional<Long> prochainEnAttente(int destinationId) {
        return jdbc.queryForList("""
                SELECT id FROM louages WHERE destination_id = ? AND etat = 'EN_ATTENTE'
                ORDER BY position_file, id LIMIT 1
                """, Long.class, destinationId).stream().findFirst();
    }

    public int positionFileMax(int destinationId) {
        Integer maximum = jdbc.queryForObject("""
                SELECT COALESCE(MAX(position_file), 0) FROM louages
                WHERE destination_id = ? AND etat NOT IN ('EN_TRAJET','ARRIVE')
                """, Integer.class, destinationId);
        return maximum == null ? 0 : maximum;
    }

    public void majEtat(long louageId, String etat) {
        jdbc.update("UPDATE louages SET etat = ? WHERE id = ?", etat, louageId);
    }

    public void ajusterPlaces(long louageId, String colonne, int delta) {
        // `colonne` provient exclusivement d'une énumération interne.
        jdbc.update("UPDATE louages SET " + colonne + " = MAX(0, " + colonne + " + ?) WHERE id = ?",
                delta, louageId);
    }

    public void journaliserTransition(long louageId, String avant, String apres,
                                      String motif, String horodatage) {
        jdbc.update("""
                INSERT INTO journal_transitions (louage_id, etat_avant, etat_apres, motif, horodatage)
                VALUES (?,?,?,?,?)
                """, louageId, avant, apres, motif, horodatage);
    }

    // ----------------------------------------------------------------- //
    // Réservations
    // ----------------------------------------------------------------- //
    public Optional<LigneReservation> reservationParCode(String code) {
        return jdbc.query(SELECT_RESERVATION + " WHERE r.code = ?", mappeurReservation,
                code == null ? "" : code.trim().toUpperCase()).stream().findFirst();
    }

    public Optional<LigneReservation> reservationParCleIdempotence(String cle) {
        return jdbc.query(SELECT_RESERVATION + " WHERE r.cle_idempotence = ?",
                mappeurReservation, cle).stream().findFirst();
    }

    public List<LigneReservation> reservationsDuLouage(long louageId) {
        return jdbc.query(SELECT_RESERVATION + " WHERE r.louage_id = ? ORDER BY r.id DESC",
                mappeurReservation, louageId);
    }

    public List<LigneReservation> reservationsDuLouageDansEtats(long louageId, List<String> etats) {
        String marques = String.join(",", etats.stream().map(e -> "?").toList());
        List<Object> parametres = new ArrayList<>();
        parametres.add(louageId);
        parametres.addAll(etats);
        return jdbc.query(SELECT_RESERVATION + " WHERE r.louage_id = ? AND r.etat IN ("
                + marques + ") ORDER BY r.id", mappeurReservation, parametres.toArray());
    }

    public List<LigneReservation> reservations(String etat, int limite) {
        if (etat == null || etat.isBlank()) {
            return jdbc.query(SELECT_RESERVATION + " ORDER BY r.id DESC LIMIT ?",
                    mappeurReservation, limite);
        }
        return jdbc.query(SELECT_RESERVATION + " WHERE r.etat = ? ORDER BY r.id DESC LIMIT ?",
                mappeurReservation, etat, limite);
    }

    public List<LigneReservation> reservationsAExpirer(String maintenantIso) {
        return jdbc.query(SELECT_RESERVATION + """
                 WHERE r.etat IN ('TEMPORAIRE','CONFIRMEE')
                   AND r.expire_le IS NOT NULL AND r.expire_le <= ?
                 ORDER BY r.id
                """, mappeurReservation, maintenantIso);
    }

    public int placesEnLigneAttribuees(long louageId) {
        Integer total = jdbc.queryForObject("""
                SELECT COALESCE(SUM(nb_places), 0) FROM reservations
                WHERE louage_id = ? AND source = 'EN_LIGNE'
                  AND etat IN ('TEMPORAIRE','CONFIRMEE','CHECK_IN_EFFECTUE','UTILISEE')
                """, Integer.class, louageId);
        return total == null ? 0 : total;
    }

    public boolean codeExiste(String code) {
        Integer nombre = jdbc.queryForObject(
                "SELECT COUNT(*) FROM reservations WHERE code = ?", Integer.class, code);
        return nombre != null && nombre > 0;
    }

    // ----------------------------------------------------------------- //
    // Passagers, historique, statistiques
    // ----------------------------------------------------------------- //
    public List<Map<String, Object>> passagersDuLouage(long louageId) {
        return jdbc.queryForList(
                "SELECT * FROM passagers WHERE louage_id = ? ORDER BY id", louageId);
    }

    public List<Map<String, Object>> historiqueDeparts(String destination, int limite) {
        String sql = """
                SELECT h.*, d.ville AS destination, v.immatriculation
                FROM historique_departs h
                JOIN destinations d ON d.id = h.destination_id
                LEFT JOIN vehicules v ON v.id = h.vehicule_id
                """;
        if (destination != null && !destination.isBlank()) {
            return jdbc.queryForList(sql + " WHERE lower(d.ville) = lower(?) "
                    + "ORDER BY h.depart_le DESC LIMIT ?", destination.trim(), limite);
        }
        return jdbc.queryForList(sql + " ORDER BY h.depart_le DESC LIMIT ?", limite);
    }

    public List<Map<String, Object>> arriveesVoyageurs(int destinationId, Integer creneau,
                                                        Integer jour) {
        StringBuilder sql = new StringBuilder(
                "SELECT arrive_le, nb_places FROM arrivees_voyageurs WHERE destination_id = ?");
        List<Object> parametres = new ArrayList<>();
        parametres.add(destinationId);
        if (creneau != null) {
            sql.append(" AND creneau_heure = ?");
            parametres.add(creneau);
        }
        if (jour != null) {
            sql.append(" AND jour_semaine = ?");
            parametres.add(jour);
        }
        return jdbc.queryForList(sql.toString(), parametres.toArray());
    }

    public int compter(String sql, Object... parametres) {
        Integer nombre = jdbc.queryForObject(sql, Integer.class, parametres);
        return nombre == null ? 0 : nombre;
    }

    // ----------------------------------------------------------------- //
    // Utilisateurs
    // ----------------------------------------------------------------- //
    public Optional<Map<String, Object>> utilisateur(String identifiant) {
        return jdbc.queryForList("SELECT * FROM utilisateurs WHERE identifiant = ?",
                identifiant == null ? "" : identifiant.trim()).stream().findFirst();
    }
}
