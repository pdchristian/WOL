package de.wolmanager.html.util

import de.wolmanager.html.data.BatchDef
import de.wolmanager.html.data.Device
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonPrimitive

/**
 * Merge-Planung für „Von Host laden“ — spiegelt `wol_app/device_merge.py`
 * (Desktop) und wird von den Android-Bridges identisch verwendet wie
 * `de.wolmanager.html.util.DeviceMerge` (iOS: `Util/DeviceMerge.swift`).
 *
 * Regeln (Parität Desktop):
 *  * **Match:** normalisierte MAC → IP (lowercase) → exakter Name — ein
 *    umbenanntes oder umgezogenes Gerät wird erkannt statt dupliziert.
 *  * **Nichts wird gelöscht** — gemergt wird nur hinzufügen/aktualisieren.
 *  * **Secrets bleiben lokal:** `password`/`api_key` werden aus dem
 *    vorhandenen Gerät übernommen; der Host Service sendet sie ohnehin nie
 *    (Protokoll v12). Neue Geräte entstehen ohne Passwort.
 *
 * Rein funktionale, Qt-/WebView-freie Funktionen → unit-testbar ohne Gerät.
 */
object DeviceMerge {

    const val ACTION_NEW = "new"
    const val ACTION_UPDATE = "update"
    const val ACTION_UNCHANGED = "unchanged"

    /* Harte Obergrenzen je Feld (wie device_merge.py — ein fremder Host kann
       die lokale Konfiguration nie aufblähen). */
    const val MAX_NAME_CHARS = 64
    const val MAX_IP_CHARS = 253
    const val MAX_USERNAME_CHARS = 64
    const val MAX_WATCH_ENTRIES = 8
    const val MAX_BATCHES = 20

    /** Öffentlicher Geräte-Eintrag aus der `get_devices`-Antwort (ohne Secrets). */
    data class Incoming(
        val name: String,
        val mac: String,
        val ip: String,
        val username: String,
        val enabled: Boolean,
        val watch: List<String>,
        val batches: List<BatchDef>,
        /** null = Feld in der Antwort nicht enthalten → bestehenden Wert behalten. */
        val allowBatch: Boolean?,
    )

    /** Eine Zeile des Merge-Plans (Checkbox-Liste der UI). */
    data class Row(
        val index: Int,
        val action: String,
        val incoming: Incoming,
        val matchedId: String?,
    )

    /** Nur Hex-Ziffern, klein — wie `device_merge.normalize_mac`. */
    fun normalizeMacKey(mac: String): String =
        mac.lowercase().filter { it in '0'..'9' || it in 'a'..'f' }

    /**
     * Rohe JSON-Einträge validieren/bereinigen. Ungültige (Name/MAC fehlend,
     * MAC-Format) fallen weg. Rückgabe: (Einträge in Reihenfolge, Anzahl
     * übersprungen). Der Index im Plan ist die Position in dieser Liste.
     */
    fun parse(arr: List<JsonObject>): Pair<List<Incoming>, Int> {
        val out = ArrayList<Incoming>(arr.size)
        var skipped = 0
        for (o in arr) {
            val name = (o["name"]?.jsonPrimitive?.contentOrNull ?: "").trim().take(MAX_NAME_CHARS)
            val mac = (o["mac"]?.jsonPrimitive?.contentOrNull ?: "").trim()
            if (name.isEmpty() || mac.isEmpty() || !Validation.isValidMac(mac)) { skipped++; continue }
            val ip = (o["ip"]?.jsonPrimitive?.contentOrNull ?: "").trim().take(MAX_IP_CHARS)
            val username = (o["username"]?.jsonPrimitive?.contentOrNull ?: "").trim().take(MAX_USERNAME_CHARS)
            val enabled = o["enabled"]?.jsonPrimitive?.booleanOrNull ?: true
            val watch = (o["watch_processes"] as? JsonArray)?.mapNotNull { el ->
                (el as? kotlinx.serialization.json.JsonPrimitive)?.contentOrNull?.trim()?.takeIf { it.isNotEmpty() }
            }?.distinct()?.take(MAX_WATCH_ENTRIES) ?: emptyList()
            val batches = (o["batches"] as? JsonArray)?.mapNotNull { el ->
                val b = el as? JsonObject ?: return@mapNotNull null
                val script = b["script"]?.jsonPrimitive?.contentOrNull ?: ""
                if (script.isBlank()) return@mapNotNull null
                BatchDef(
                    id = (b["id"]?.jsonPrimitive?.contentOrNull ?: "").ifBlank { "b-import" },
                    name = (b["name"]?.jsonPrimitive?.contentOrNull ?: "").take(MAX_NAME_CHARS),
                    script = script,
                    timeout = b["timeout"]?.jsonPrimitive?.intOrNull ?: 120,
                )
            }?.take(MAX_BATCHES) ?: emptyList()
            val allowBatch = o["allow_batch"]?.jsonPrimitive?.booleanOrNull
            out += Incoming(name, mac, ip, username, enabled, watch, batches, allowBatch)
        }
        return out to skipped
    }

    /** Match gegen den lokalen Bestand: MAC → IP → exakter Name (Parität Desktop). */
    fun matchOf(inc: Incoming, existing: List<Device>): Device? {
        val macKey = normalizeMacKey(inc.mac)
        existing.firstOrNull { normalizeMacKey(it.mac) == macKey }?.let { return it }
        val ip = inc.ip.lowercase()
        if (ip.isNotEmpty()) existing.firstOrNull { it.ip.lowercase() == ip }?.let { return it }
        return existing.firstOrNull { it.name == inc.name }
    }

    /** Merge-Plan: eine Zeile pro gültigem Incoming-Eintrag, mit Aktion + Match. */
    fun plan(parsed: List<Incoming>, existing: List<Device>): List<Row> =
        parsed.mapIndexed { i, inc ->
            val m = matchOf(inc, existing)
            val action = when {
                m == null -> ACTION_NEW
                differs(inc, m) -> ACTION_UPDATE
                else -> ACTION_UNCHANGED
            }
            Row(i, action, inc, m?.id)
        }

    /** true, wenn mindestens ein öffentliches Feld abweicht (→ Update nötig). */
    fun differs(inc: Incoming, d: Device): Boolean =
        normalizeMacKey(inc.mac) != normalizeMacKey(d.mac) ||
            inc.ip.lowercase() != d.ip.lowercase() ||
            inc.username != d.username ||
            inc.enabled != d.enabled ||
            inc.watch != d.watchProcesses ||
            inc.allowBatch != null && inc.allowBatch != d.allowBatch ||
            batchSignature(inc.batches) != batchSignature(d.batches)

    /** Batch-Vergleich ohne IDs (gleicher Inhalt = gleich, kein Churn nach Re-Merge). */
    private fun batchSignature(batches: List<BatchDef>): List<String> =
        batches.map { "${it.name}|${it.script}|${it.timeout}" }

    /**
     * Einen Plan-Eintrag anwenden. [match] ist das gefundene Gerät **inkl.
     * seiner secrets-Felder** (der Bridge-Caller setzt password/api_key aus
     * dem SecureStore — die Repo-Snapshot-Felder sind stets leer).
     * Secrets werden nie überschrieben; neue Geräte bleiben ohne Passwort.
     */
    fun apply(inc: Incoming, match: Device?): Device {
        val base = match ?: Device(name = inc.name)
        return base.copy(
            name = inc.name,
            mac = Validation.normalizeMac(inc.mac),
            ip = inc.ip,
            username = inc.username,
            enabled = inc.enabled,
            // Fehlende/leere Listen im Host-Eintrag = bestehende behalten (Import-Regel).
            watchProcesses = if (inc.watch.isNotEmpty()) inc.watch else base.watchProcesses,
            batches = if (inc.batches.isNotEmpty()) inc.batches else base.batches,
            allowBatch = inc.allowBatch ?: base.allowBatch,
        )
    }
}
