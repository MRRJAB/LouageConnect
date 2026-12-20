package tn.louageconnect.gafsa;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import tn.louageconnect.gafsa.domain.EtatLouage;
import tn.louageconnect.gafsa.domain.EtatReservation;
import tn.louageconnect.gafsa.domain.LigneLouage;

/** Tests unitaires des règles de transition d'état (sans serveur ni base). */
class CycleDeVieTest {

    @Test
    @DisplayName("Un louage en attente ne peut pas partir directement")
    void transitionsLouageInterdites() {
        assertFalse(EtatLouage.EN_ATTENTE.peutAllerVers(EtatLouage.EN_TRAJET));
        assertFalse(EtatLouage.EN_ATTENTE.peutAllerVers(EtatLouage.COMPLET));
        assertFalse(EtatLouage.ARRIVE.peutAllerVers(EtatLouage.EN_REMPLISSAGE));
        assertFalse(EtatLouage.ARRIVE.peutAllerVers(EtatLouage.EN_TRAJET));
        assertFalse(EtatLouage.EN_TRAJET.peutAllerVers(EtatLouage.COMPLET));
    }

    @Test
    @DisplayName("Les transitions normales du remplissage sont autorisées")
    void transitionsLouageAutorisees() {
        assertTrue(EtatLouage.EN_ATTENTE.peutAllerVers(EtatLouage.EN_REMPLISSAGE));
        assertTrue(EtatLouage.EN_REMPLISSAGE.peutAllerVers(EtatLouage.PRESQUE_COMPLET));
        assertTrue(EtatLouage.PRESQUE_COMPLET.peutAllerVers(EtatLouage.COMPLET));
        assertTrue(EtatLouage.COMPLET.peutAllerVers(EtatLouage.PRET_A_PARTIR));
        assertTrue(EtatLouage.PRET_A_PARTIR.peutAllerVers(EtatLouage.EN_TRAJET));
        assertTrue(EtatLouage.EN_TRAJET.peutAllerVers(EtatLouage.ARRIVE));
        // Retour arrière après annulation ou expiration d'une réservation
        assertTrue(EtatLouage.COMPLET.peutAllerVers(EtatLouage.PRESQUE_COMPLET));
        assertTrue(EtatLouage.PRESQUE_COMPLET.peutAllerVers(EtatLouage.EN_REMPLISSAGE));
    }

    @Test
    @DisplayName("Seuls les états de remplissage acceptent des réservations")
    void etatsReservables() {
        assertTrue(EtatLouage.RESERVABLES.contains(EtatLouage.EN_REMPLISSAGE));
        assertTrue(EtatLouage.RESERVABLES.contains(EtatLouage.PRESQUE_COMPLET));
        assertFalse(EtatLouage.RESERVABLES.contains(EtatLouage.EN_ATTENTE));
        assertFalse(EtatLouage.RESERVABLES.contains(EtatLouage.COMPLET));
        assertFalse(EtatLouage.RESERVABLES.contains(EtatLouage.PRET_A_PARTIR));
    }

    @Test
    @DisplayName("Le cycle de vie des réservations interdit les raccourcis")
    void transitionsReservation() {
        assertTrue(EtatReservation.TEMPORAIRE.peutAllerVers(EtatReservation.CONFIRMEE));
        assertFalse(EtatReservation.TEMPORAIRE.peutAllerVers(
                EtatReservation.CHECK_IN_EFFECTUE));
        assertTrue(EtatReservation.CONFIRMEE.peutAllerVers(EtatReservation.CHECK_IN_EFFECTUE));
        assertFalse(EtatReservation.EXPIREE.peutAllerVers(EtatReservation.CONFIRMEE));
        assertFalse(EtatReservation.ANNULEE.peutAllerVers(EtatReservation.CONFIRMEE));
        assertFalse(EtatReservation.UTILISEE.peutAllerVers(EtatReservation.ANNULEE));
    }

    @Test
    @DisplayName("Chaque état de réservation vise la bonne colonne de places")
    void colonnesDePlaces() {
        assertTrue("places_bloquees".equals(EtatReservation.TEMPORAIRE.colonnePlaces()));
        assertTrue("places_reservees".equals(EtatReservation.CONFIRMEE.colonnePlaces()));
        assertTrue("places_occupees".equals(
                EtatReservation.CHECK_IN_EFFECTUE.colonnePlaces()));
    }

    @Test
    @DisplayName("L'invariant de comptabilité des places est respecté")
    void comptabilitePlaces() {
        LigneLouage ligne = new LigneLouage(1L, 1, 1, "EN_REMPLISSAGE", 1, 8,
                2, 1, 3, null, null, null, null, "121 TU 3301", "Vito", "Slim",
                "Sfax", 15.0, 150, 180.0);
        assertTrue(ligne.placesLibres() == 2);
        assertTrue(ligne.placesLibres() + ligne.placesBloquees() + ligne.placesReservees()
                + ligne.placesOccupees() == ligne.capacite());
        assertTrue("gafsa:1".equals(ligne.idGlobal("gafsa")));
    }
}
