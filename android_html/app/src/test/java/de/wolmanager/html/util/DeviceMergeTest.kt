package de.wolmanager.html.util

import de.wolmanager.html.data.BatchDef
import de.wolmanager.html.data.Device
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Merge-Planung für „Von Host laden“ — Parität zu wol_app/device_merge.py:
 * Match MAC→IP→Name, Aktionen, Secrets bleiben lokal. Reine JVM-Tests.
 */
class DeviceMergeTest {

    private val json = Json { ignoreUnknownKeys = true }

    private fun obj(text: String): JsonObject = json.parseToJsonElement(text) as JsonObject

    private fun entries(vararg texts: String): List<JsonObject> = texts.map { obj(it) }

    private val existing = listOf(
        Device(id = "m1", name = "Gaming-PC", mac = "AA:BB:CC:DD:EE:FF", ip = "192.168.2.40",
            username = "admin", watchProcesses = listOf("llama-server.exe:8080")),
        Device(id = "m2", name = "NAS", mac = "11:22:33:44:55:66", ip = "192.168.2.9", enabled = false),
    )

    @Test
    fun parseSkipsInvalidAndCaps() {
        val (parsed, skipped) = DeviceMerge.parse(
            entries(
                """{"name":"A","mac":"AA:BB:CC:DD:EE:01"}""",
                """{"name":"","mac":"AA:BB:CC:DD:EE:02"}""",      // Name fehlt
                """{"name":"B","mac":"not-a-mac"}""",              // MAC ungültig
                """{"name":"C","mac":"AA:BB:CC:DD:EE:03","watch_processes":["a","a","b"]}""",
            ),
        )
        assertEquals(2, skipped)
        assertEquals(listOf("A", "C"), parsed.map { it.name })
        assertEquals(listOf("a", "b"), parsed[1].watch) // dedup wie Windows
    }

    @Test
    fun matchByMacThenIpThenName() {
        val byMac = DeviceMerge.parse(entries("""{"name":"Umbenannt","mac":"aa:bb:cc:dd:ee:ff"}""")).first.first()
        assertEquals("m1", DeviceMerge.matchOf(byMac, existing)?.id)

        val byIp = DeviceMerge.parse(entries("""{"name":"Neu","mac":"22:22:22:22:22:22","ip":"192.168.2.9"}""")).first.first()
        assertEquals("m2", DeviceMerge.matchOf(byIp, existing)?.id)

        val byName = DeviceMerge.parse(entries("""{"name":"NAS","mac":"33:33:33:33:33:33"}""")).first.first()
        assertEquals("m2", DeviceMerge.matchOf(byName, existing)?.id)

        val none = DeviceMerge.parse(entries("""{"name":"Fremd","mac":"44:44:44:44:44:44","ip":"10.0.0.1"}""")).first.first()
        assertNull(DeviceMerge.matchOf(none, existing))
    }

    @Test
    fun planClassifiesNewUpdateUnchanged() {
        val (parsed, _) = DeviceMerge.parse(
            entries(
                """{"name":"Gaming-PC","mac":"AA:BB:CC:DD:EE:FF","ip":"192.168.2.40","username":"admin","enabled":true,"watch_processes":["llama-server.exe:8080"]}""",
                """{"name":"Gaming-PC","mac":"AA:BB:CC:DD:EE:FF","ip":"192.168.2.77","username":"admin"}""",
                """{"name":"Frisch","mac":"99:88:77:66:55:44","ip":"192.168.2.80"}""",
            ),
        )
        val rows = DeviceMerge.plan(parsed, existing)
        assertEquals(listOf(DeviceMerge.ACTION_UNCHANGED, DeviceMerge.ACTION_UPDATE, DeviceMerge.ACTION_NEW),
            rows.map { it.action })
        assertEquals("m1", rows[0].matchedId)
        assertNull(rows[2].matchedId)
    }

    @Test
    fun batchContentWithoutIdsCountsAsSame() {
        val withBatches = existing.first().copy(
            batches = listOf(BatchDef(id = "b-old", name = "Sync", script = "sync.bat", timeout = 60)),
        )
        val inc = DeviceMerge.parse(
            entries("""{"name":"Gaming-PC","mac":"AA:BB:CC:DD:EE:FF","ip":"192.168.2.40","username":"admin","watch_processes":["llama-server.exe:8080"],"batches":[{"id":"b1-imp","name":"Sync","script":"sync.bat","timeout":60}]}"""),
        ).first.first()
        assertTrue(!DeviceMerge.differs(inc, withBatches)) // andere ID, gleicher Inhalt → unchanged
        val changed = inc.copy(batches = listOf(BatchDef(id = "b1-imp", name = "Sync", script = "sync2.bat", timeout = 60)))
        assertTrue(DeviceMerge.differs(changed, withBatches))
    }

    @Test
    fun applyKeepsSecretsAndMissingLists() {
        val match = existing[1].copy(password = "lokal", apiKey = "sk-lokal")
        val inc = DeviceMerge.parse(
            entries("""{"name":"NAS neu","mac":"11:22:33:44:55:66","ip":"192.168.2.9","enabled":true}"""),
        ).first.first()
        val merged = DeviceMerge.apply(inc, match)
        assertEquals("m2", merged.id)
        assertEquals("lokal", merged.password)   // Secrets bleiben erhalten
        assertEquals("sk-lokal", merged.apiKey)
        assertEquals("NAS neu", merged.name)
        assertTrue(merged.enabled)
        assertEquals(emptyList<String>(), merged.watchProcesses) // m2 hatte keine
    }

    @Test
    fun applyEmptyListsKeepExistingAndNewDeviceHasNoSecrets() {
        val match = existing.first().copy(watchProcesses = listOf("a"), allowBatch = true,
            batches = listOf(BatchDef(id = "b1", name = "x", script = "x", timeout = 5)))
        val inc = DeviceMerge.parse(entries("""{"name":"Gaming-PC","mac":"AA:BB:CC:DD:EE:FF","ip":"192.168.2.40"}""")).first.first()
        assertNull(inc.allowBatch) // Feld fehlend → bestehenden Wert behalten
        val merged = DeviceMerge.apply(inc, match)
        assertEquals(listOf("a"), merged.watchProcesses)
        assertEquals(1, merged.batches.size)
        assertTrue(merged.allowBatch)

        val fresh = DeviceMerge.apply(
            DeviceMerge.parse(entries("""{"name":"Neu","mac":"AA:AA:AA:AA:AA:AA","allow_batch":true}""")).first.first(),
            null,
        )
        assertEquals("", fresh.password)
        assertEquals("", fresh.apiKey)
        assertTrue(fresh.allowBatch)
        assertNotNull(fresh.id) // neue Geräte-ID vom Repo (hier Default "")
    }
}
