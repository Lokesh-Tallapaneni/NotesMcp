package app.notesmcp.android.domain.model

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * A live reading lists every running conversation, so one it leaves out has stopped (an idle one closed), even
 * though the page that was read before still says it runs.
 */
class ConversationRunningTest {
    private val chat =
        Chat("c1", ChatKind.DIRECT, "Planner", ChatMode.AUTO, false, false, emptyList(), null, null, null, 0)
    private val use = Usage(12.0, 210L * 1024 * 1024)
    private val row = ConversationRow(chat, "First conversation", running = true, waitingForRoom = false, usage = use)

    private fun readings(vararg chats: String) = UsageReadings(emptyMap(), chats.associateWith { use }, use)

    @Test
    fun `before any live reading the page decides`() {
        assertTrue(row.isRunning(null))
        assertEquals(use, row.usageNow(null))
    }

    @Test
    fun `a live reading that lists it shows it running with its use`() {
        assertTrue(row.isRunning(readings("c1")))
        assertEquals(use, row.usageNow(readings("c1")))
    }

    @Test
    fun `a live reading that leaves it out shows it stopped`() {
        assertFalse(row.isRunning(readings("other")))
        assertNull(row.usageNow(readings("other")))
    }

    @Test
    fun `an empty live reading shows it stopped`() {
        assertFalse(row.isRunning(UsageReadings(emptyMap(), emptyMap(), null)))
    }

    @Test
    fun `a live reading can show a conversation the page thought stopped as running`() {
        assertTrue(row.copy(running = false).isRunning(readings("c1")))
    }
}
