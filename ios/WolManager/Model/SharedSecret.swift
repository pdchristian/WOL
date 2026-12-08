import Foundation

/// Kandidaten für die Frage „Secret auf die anderen Geräte übernehmen?" — Parität
/// zu `wol_app/shared_password.py` (Desktop) und `SharedSecret.kt` (Android), damit
/// Brücke und Tests dieselbe Erkennung benutzen.
///
/// Das Passwort hängt am Login und wird deshalb am Benutzer festgemacht (das prüft
/// die UI, weil ihr die gespeicherten Passwörter nicht bekannt sind). Der API-Key
/// gehört dagegen zum Inferenz-Server, nicht zu einem Login – sein Angebot umfasst
/// alle anderen Geräte.
enum SharedSecret {

    /// Geräte-IDs, deren gespeicherter API-Key von `key` abweicht.
    ///
    /// - Parameters:
    ///   - stored: `(deviceId, gespeicherterKey)`-Paare in Geräte-Reihenfolge.
    ///   - key: der gerade gespeicherte Key. Leer heißt „nichts eingetragen" — dann
    ///     gibt es nichts anzubieten (ein leeres Feld bedeutet „Key behalten").
    ///   - excludeId: das gerade gespeicherte Gerät.
    ///
    /// Sind alle anderen bereits identisch, kommt ein leeres Array zurück – das
    /// Bestätigungs-Popup wäre dann reiner Lärm (wie auf dem Desktop).
    static func apiKeyShareIds(_ stored: [(id: String, apiKey: String)],
                               key: String, excludeId: String) -> [String] {
        if key.isEmpty { return [] }
        return stored.filter { $0.id != excludeId && $0.apiKey != key }.map { $0.id }
    }
}
