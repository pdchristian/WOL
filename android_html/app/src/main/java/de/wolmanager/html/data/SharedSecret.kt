package de.wolmanager.html.data

/**
 * Kandidaten für die Frage „Secret auf die anderen Geräte übernehmen?" —
 * Parität zu `wol_app/shared_password.py` (Desktop), damit Brücke und Tests
 * dieselbe Erkennung benutzen.
 *
 * Das Passwort hängt am Login und wird deshalb am Benutzer festgemacht (das
 * prüft die UI, weil ihr die gespeicherten Passwörter nicht bekannt sind).
 * Der API-Key gehört dagegen zum Inferenz-Server, nicht zu einem Login – sein
 * Angebot umfasst alle anderen Geräte.
 */
object SharedSecret {

    /**
     * Geräte-IDs, deren gespeicherter API-Key von [key] abweicht.
     *
     * @param stored    `(deviceId, gespeicherterKey)`-Paare in Geräte-Reihenfolge.
     * @param key       der gerade gespeicherte Key; leer heißt „nichts eingetragen"
     *                  → nichts anzubieten (die UI lässt ein leeres Feld = Key behalten).
     * @param excludeId das gerade gespeicherte Gerät.
     *
     * Sind alle anderen bereits identisch, kommt eine leere Liste zurück – das
     * Bestätigungs-Popup wäre dann reiner Lärm (wie auf dem Desktop).
     */
    fun apiKeyShareIds(stored: List<Pair<String, String>>, key: String, excludeId: String): List<String> {
        if (key.isEmpty()) return emptyList()
        return stored.filter { (id, have) -> id != excludeId && have != key }.map { it.first }
    }
}
