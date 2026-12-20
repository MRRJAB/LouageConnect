package tn.louageconnect.gafsa.config;

import java.util.List;

import org.springframework.boot.context.properties.ConfigurationProperties;

/** Paramètres de la station et règles métier (préfixe {@code station.*}). */
@ConfigurationProperties(prefix = "station")
public class ParametresStation {

    private String id = "gafsa";
    private String nom = "Station de Gafsa";
    private String ville = "Gafsa";
    private String versionContrat = "1.0.0";
    private String cheminBase = "../data/gafsa.db";
    private String cleService = "dev-cle-service-gafsa";
    private String cleAdmin = "dev-cle-admin-gafsa";
    private String jwtSecret = "dev-gafsa-jwt-secret-a-changer";
    private int jwtDureeMinutes = 480;
    private String motDePasseAgent = "agent-gafsa-2026";
    private String webhookUrl = "http://127.0.0.1:8000/webhooks/stations";
    private String webhookCle = "dev-cle-webhook";
    private boolean webhookActif = true;
    private int webhookTentativesMax = 8;
    private List<String> corsOrigines = List.of("http://localhost:5173");
    private Regles regles = new Regles();

    /** Règles métier explicites, ajustables pour les simulations. */
    public static class Regles {
        private int seuilPresqueComplet = 2;
        private int dureeBlocageSecondes = 180;
        private int delaiPresentationSecondes = 1800;
        private double quotaReservationEnLigne = 0.75;
        private double occupationMinDepartForce = 0.625;
        private int placesMaxParReservation = 4;

        public int getSeuilPresqueComplet() { return seuilPresqueComplet; }
        public void setSeuilPresqueComplet(int v) { this.seuilPresqueComplet = v; }
        public int getDureeBlocageSecondes() { return dureeBlocageSecondes; }
        public void setDureeBlocageSecondes(int v) { this.dureeBlocageSecondes = v; }
        public int getDelaiPresentationSecondes() { return delaiPresentationSecondes; }
        public void setDelaiPresentationSecondes(int v) { this.delaiPresentationSecondes = v; }
        public double getQuotaReservationEnLigne() { return quotaReservationEnLigne; }
        public void setQuotaReservationEnLigne(double v) { this.quotaReservationEnLigne = v; }
        public double getOccupationMinDepartForce() { return occupationMinDepartForce; }
        public void setOccupationMinDepartForce(double v) { this.occupationMinDepartForce = v; }
        public int getPlacesMaxParReservation() { return placesMaxParReservation; }
        public void setPlacesMaxParReservation(int v) { this.placesMaxParReservation = v; }
    }

    public String getId() { return id; }
    public void setId(String v) { this.id = v; }
    public String getNom() { return nom; }
    public void setNom(String v) { this.nom = v; }
    public String getVille() { return ville; }
    public void setVille(String v) { this.ville = v; }
    public String getVersionContrat() { return versionContrat; }
    public void setVersionContrat(String v) { this.versionContrat = v; }
    public String getCheminBase() { return cheminBase; }
    public void setCheminBase(String v) { this.cheminBase = v; }
    public String getCleService() { return cleService; }
    public void setCleService(String v) { this.cleService = v; }
    public String getCleAdmin() { return cleAdmin; }
    public void setCleAdmin(String v) { this.cleAdmin = v; }
    public String getJwtSecret() { return jwtSecret; }
    public void setJwtSecret(String v) { this.jwtSecret = v; }
    public int getJwtDureeMinutes() { return jwtDureeMinutes; }
    public void setJwtDureeMinutes(int v) { this.jwtDureeMinutes = v; }
    public String getMotDePasseAgent() { return motDePasseAgent; }
    public void setMotDePasseAgent(String v) { this.motDePasseAgent = v; }
    public String getWebhookUrl() { return webhookUrl; }
    public void setWebhookUrl(String v) { this.webhookUrl = v; }
    public String getWebhookCle() { return webhookCle; }
    public void setWebhookCle(String v) { this.webhookCle = v; }
    public boolean isWebhookActif() { return webhookActif; }
    public void setWebhookActif(boolean v) { this.webhookActif = v; }
    public int getWebhookTentativesMax() { return webhookTentativesMax; }
    public void setWebhookTentativesMax(int v) { this.webhookTentativesMax = v; }
    public List<String> getCorsOrigines() { return corsOrigines; }
    public void setCorsOrigines(List<String> v) { this.corsOrigines = v; }
    public Regles getRegles() { return regles; }
    public void setRegles(Regles v) { this.regles = v; }
}
