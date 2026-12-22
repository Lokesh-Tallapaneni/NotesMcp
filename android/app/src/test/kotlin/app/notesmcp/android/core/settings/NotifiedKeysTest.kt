package app.notesmcp.android.core.settings

import org.junit.Assert.assertEquals
import org.junit.Test

/** The cap on remembered reminders drops the ones notified longest ago, never a recent one. */
class NotifiedKeysTest {
    @Test
    fun `the oldest notified are dropped first`() {
        assertEquals(listOf("b", "c", "d"), keepNewestNotified(listOf("a", "b", "c"), listOf("d"), max = 3))
    }

    @Test
    fun `a key notified again moves to the newest end`() {
        assertEquals(listOf("b", "c", "a"), keepNewestNotified(listOf("a", "b", "c"), listOf("a"), max = 3))
    }
}
