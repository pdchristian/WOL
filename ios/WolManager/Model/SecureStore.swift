import Foundation
import Security

/*
 * Verschlüsselter Speicher für Geräte-Passwörter und API-Keys (iOS Keychain).
 * devices.json bleibt dadurch frei von Klartext-Zugangsdaten.
 * Analog zu SecureStore.kt (Android: EncryptedSharedPreferences).
 */
open class SecureStore {

    private let service = "de.wolmanager.device"

    open func getPassword(deviceId: String) -> String {
        var query: [String: Any] = baseQuery(deviceId)
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne

        var item: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &item)
        guard status == errSecSuccess, let data = item as? Data else { return "" }
        return String(data: data, encoding: .utf8) ?? ""
    }

    open func setPassword(deviceId: String, password: String) {
        if password.isEmpty {
            removePassword(deviceId: deviceId)
            return
        }
        let data = Data(password.utf8)
        var query: [String: Any] = baseQuery(deviceId)
        let attributes: [String: Any] = [kSecValueData as String: data]
        let status = SecItemUpdate(query as CFDictionary, attributes as CFDictionary)
        if status == errSecItemNotFound {
            query[kSecValueData as String] = data
            SecItemAdd(query as CFDictionary, nil)
        }
    }

    open func removePassword(deviceId: String) {
        SecItemDelete(baseQuery(deviceId) as CFDictionary)
    }

    // ── API-Key der Inferenz-API desselben Geräts (Protokoll v10) ───────────

    open func getApiKey(deviceId: String) -> String {
        var query: [String: Any] = baseQuery(deviceId, prefix: "key")
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne

        var item: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &item)
        guard status == errSecSuccess, let data = item as? Data else { return "" }
        return String(data: data, encoding: .utf8) ?? ""
    }

    open func setApiKey(deviceId: String, apiKey: String) {
        if apiKey.isEmpty {
            removeApiKey(deviceId: deviceId)
            return
        }
        let data = Data(apiKey.utf8)
        var query: [String: Any] = baseQuery(deviceId, prefix: "key")
        let attributes: [String: Any] = [kSecValueData as String: data]
        let status = SecItemUpdate(query as CFDictionary, attributes as CFDictionary)
        if status == errSecItemNotFound {
            query[kSecValueData as String] = data
            SecItemAdd(query as CFDictionary, nil)
        }
    }

    open func removeApiKey(deviceId: String) {
        SecItemDelete(baseQuery(deviceId, prefix: "key") as CFDictionary)
    }

    private func baseQuery(_ deviceId: String, prefix: String = "pw") -> [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: "\(prefix)_\(deviceId)",
            // Nach dem ersten Entsperren verfügbar (Wecker ohne UI), gerätegebunden.
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
        ]
    }
}
