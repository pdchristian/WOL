import Foundation

/*
 * Merge-Planung für „Von Host laden" (Protokoll v12, get_devices) — spiegelt
 * `wol_app/device_merge.py` (Desktop) und ist der Parallellaunch zu
 * `de.wolmanager.html.util.DeviceMerge` (Android).
 *
 * Regeln (Parität Desktop):
 *  * **Match:** normalisierte MAC → IP (lowercase) → exakter Name — ein
 *    umbenanntes oder umgezogenes Gerät wird erkannt statt dupliziert.
 *  * **Nichts wird gelöscht** — gemergt wird nur hinzufügen/aktualisieren.
 *  * **Secrets bleiben lokal:** `password`/`api_key` werden aus dem
 *    vorhandenen Gerät übernommen; der Host Service sendet sie ohnehin nie
 *    (Protokoll v12). Neue Geräte entstehen ohne Passwort.
 *
 * Rein funktionale, Webview-freie Funktionen → unit-testbar ohne Gerät.
 */

enum MergeAction: String {
    case new = "new"
    case update = "update"
    case unchanged = "unchanged"
}

/// Öffentlicher Geräte-Eintrag aus der `get_devices`-Antwort (ohne Secrets).
struct IncomingDevice {
    let name: String
    let mac: String
    let ip: String
    let username: String
    let enabled: Bool
    let watch: [String]
    let batches: [BatchDef]
    /// nil = Feld in der Antwort nicht enthalten → bestehenden Wert behalten.
    let allowBatch: Bool?
}

/// Eine Zeile des Merge-Plans (Checkbox-Liste der UI).
struct MergeRow {
    let index: Int
    let action: MergeAction
    let incoming: IncomingDevice
    let matchedId: String?
}

enum DeviceMerge {

    /* Harte Obergrenzen je Feld (wie device_merge.py — ein fremder Host kann
       die lokale Konfiguration nie aufblähen). */
    static let maxNameChars = 64
    static let maxIpChars = 253
    static let maxUsernameChars = 64
    static let maxWatchEntries = 8
    static let maxBatches = 20

    /// Nur Hex-Ziffern, klein — wie `device_merge.normalize_mac`.
    static func normalizeMacKey(_ mac: String) -> String {
        String(mac.lowercased().filter { "0123456789abcdef".contains($0) })
    }

    /// Rohe JSON-Einträge validieren/bereinigen. Ungültige (Name/MAC fehlend,
    /// MAC-Format) fallen weg. Rückgabe: (Einträge in Reihenfolge, Anzahl
    /// übersprungen). Der Index im Plan ist die Position in dieser Liste.
    static func parse(_ arr: [[String: Any]]) -> (entries: [IncomingDevice], skipped: Int) {
        var out: [IncomingDevice] = []
        var skipped = 0
        for o in arr {
            let name = cap(str(o["name"]).trimmingCharacters(in: .whitespacesAndNewlines), maxNameChars)
            let mac = str(o["mac"]).trimmingCharacters(in: .whitespacesAndNewlines)
            if name.isEmpty || mac.isEmpty || !Validation.isValidMac(mac) { skipped += 1; continue }
            let ip = cap(str(o["ip"]).trimmingCharacters(in: .whitespacesAndNewlines), maxIpChars)
            let username = cap(str(o["username"]).trimmingCharacters(in: .whitespacesAndNewlines), maxUsernameChars)
            let enabled = (o["enabled"] as? Bool) ?? true
            let watch = parseWatch(o["watch_processes"])
            let batches = parseBatches(o["batches"])
            let allowBatch = o["allow_batch"] as? Bool
            out.append(IncomingDevice(name: name, mac: mac, ip: ip, username: username,
                                      enabled: enabled, watch: watch, batches: batches,
                                      allowBatch: allowBatch))
        }
        return (out, skipped)
    }

    /// Match gegen den lokalen Bestand: MAC → IP → exakter Name (Parität Desktop).
    static func matchOf(_ inc: IncomingDevice, _ existing: [Device]) -> Device? {
        let macKey = normalizeMacKey(inc.mac)
        if let m = existing.first(where: { normalizeMacKey($0.mac) == macKey }) { return m }
        let ip = inc.ip.lowercased()
        if !ip.isEmpty, let m = existing.first(where: { $0.ip.lowercased() == ip }) { return m }
        return existing.first(where: { $0.name == inc.name })
    }

    /// Merge-Plan: eine Zeile pro gültigem Incoming-Eintrag, mit Aktion + Match.
    static func plan(_ parsed: [IncomingDevice], _ existing: [Device]) -> [MergeRow] {
        parsed.enumerated().map { i, inc in
            let m = matchOf(inc, existing)
            let action: MergeAction
            if m == nil { action = .new }
            else if differs(inc, m!) { action = .update }
            else { action = .unchanged }
            return MergeRow(index: i, action: action, incoming: inc, matchedId: m?.id)
        }
    }

    /// true, wenn mindestens ein öffentliches Feld abweicht (→ Update nötig).
    static func differs(_ inc: IncomingDevice, _ d: Device) -> Bool {
        if normalizeMacKey(inc.mac) != normalizeMacKey(d.mac) { return true }
        if inc.ip.lowercased() != d.ip.lowercased() { return true }
        if inc.username != d.username { return true }
        if inc.enabled != d.enabled { return true }
        if inc.watch != d.watchProcesses { return true }
        if let a = inc.allowBatch, a != d.allowBatch { return true }
        return batchSignature(inc.batches) != batchSignature(d.batches)
    }

    /// Batch-Vergleich ohne IDs (gleicher Inhalt = gleich, kein Churn nach Re-Merge).
    static func batchSignature(_ batches: [BatchDef]) -> [String] {
        batches.map { "\($0.name)|\($0.script)|\($0.timeout)" }
    }

    /*
     * Einen Plan-Eintrag anwenden. `match` ist das gefundene Gerät **inkl.
     * seiner secrets-Felder** (der Bridge-Caller setzt password/api_key aus
     * dem Keychain — die Repo-Snapshot-Felder sind stets leer).
     * Secrets werden nie überschrieben; neue Geräte bleiben ohne Passwort.
     */
    static func apply(_ inc: IncomingDevice, _ match: Device?) -> Device {
        var dev = match ?? Device(name: inc.name)
        dev.name = inc.name
        dev.mac = Validation.normalizeMac(inc.mac)
        dev.ip = inc.ip
        dev.username = inc.username
        dev.enabled = inc.enabled
        // Fehlende/leere Listen im Host-Eintrag = bestehende behalten (Import-Regel).
        if !inc.watch.isEmpty { dev.watchProcesses = inc.watch }
        if !inc.batches.isEmpty { dev.batches = inc.batches }
        if let a = inc.allowBatch { dev.allowBatch = a }
        return dev
    }

    // ── Helfer ──────────────────────────────────────────────────────────────

    private static func str(_ v: Any?) -> String {
        if let s = v as? String { return s }
        if let n = v as? NSNumber { return n.stringValue }
        return ""
    }

    private static func cap(_ s: String, _ n: Int) -> String { String(s.prefix(n)) }

    /// "name:port"-Einträge trimmen, Duplikate entfernen, auf maxWatchEntries kappen.
    private static func parseWatch(_ v: Any?) -> [String] {
        guard let arr = v as? [Any] else { return [] }
        var seen = Set<String>()
        var out: [String] = []
        for el in arr {
            let s = str(el).trimmingCharacters(in: .whitespacesAndNewlines)
            if s.isEmpty || seen.contains(s) { continue }
            seen.insert(s)
            out.append(s)
            if out.count >= maxWatchEntries { break }
        }
        return out
    }

    /// Einträge ohne Script fallen weg; leere Batch-ID → "b-import"; Timeout-Default 120.
    private static func parseBatches(_ v: Any?) -> [BatchDef] {
        guard let arr = v as? [[String: Any]] else { return [] }
        var out: [BatchDef] = []
        for b in arr {
            let script = str(b["script"])
            if script.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { continue }
            let id = str(b["id"]).isEmpty ? "b-import" : str(b["id"])
            out.append(BatchDef(id: id,
                                name: cap(str(b["name"]), maxNameChars),
                                script: script,
                                timeout: (b["timeout"] as? Int) ?? 120))
            if out.count >= maxBatches { break }
        }
        return out
    }
}
