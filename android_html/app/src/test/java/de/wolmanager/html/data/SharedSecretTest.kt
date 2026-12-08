package de.wolmanager.html.data

import org.junit.Assert.assertEquals
import org.junit.Test

/** Reine Kandidaten-Erkennung – Parität zu tests/test_shared_password.py (Desktop). */
class SharedSecretTest {

    private val stored = listOf(
        "src" to "sk-eins",
        "a" to "sk-anderer",
        "b" to "sk-eins",
        "c" to "",
    )

    @Test
    fun apiKeyShareIds_skippedWhenKeyEmpty() {
        // Leeres Feld = gespeicherten Key behalten → nie fragen (wie Desktop/Mobile-UI).
        assertEquals(emptyList<String>(), SharedSecret.apiKeyShareIds(stored, "", "src"))
    }

    @Test
    fun apiKeyShareIds_skipsSourceAndIdentical() {
        assertEquals(listOf("a", "c"), SharedSecret.apiKeyShareIds(stored, "sk-eins", "src"))
    }

    @Test
    fun apiKeyShareIds_emptyWhenNothingWouldChange() {
        val same = listOf("src" to "sk-x", "a" to "sk-x")
        assertEquals(emptyList<String>(), SharedSecret.apiKeyShareIds(same, "sk-x", "src"))
    }

    @Test
    fun apiKeyShareIds_coversEveryOtherDevice() {
        // Anders als beim Passwort: kein Benutzer-Filter, der Key gehört zum Server.
        assertEquals(listOf("a", "b", "c"), SharedSecret.apiKeyShareIds(stored, "neu", "src"))
    }
}
