package app.notesmcp.android.ui.navigation

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PhoneBarTest {
    private val bar = Destination.entries.filter { it.onPhoneBar }
    private val menu = Destination.entries.filter { !it.onPhoneBar }

    @Test
    fun `the phone bar is Today, Inbox, Tasks, Notes and Map in that order, as the spec says`() {
        assertEquals(
            listOf(Destination.TODAY, Destination.INBOX, Destination.TASKS, Destination.NOTES, Destination.MAP),
            bar
        )
    }

    @Test
    fun `the Map is on the bar and no longer repeated in the menu`() {
        assertTrue(Destination.MAP in bar)
        assertFalse(Destination.MAP in menu)
    }

    @Test
    fun `every screen is reachable from the bar or the menu`() {
        assertEquals(Destination.entries.toSet(), (bar + menu).toSet())
        assertTrue(bar.intersect(menu.toSet()).isEmpty())
    }

    @Test
    fun `the bar stays small enough to read on a phone`() {
        assertTrue(bar.size <= 5)
    }
}
