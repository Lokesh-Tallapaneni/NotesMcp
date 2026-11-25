package app.notesmcp.android.ui.navigation

import app.notesmcp.android.ui.feature.settings.nextThirdTab
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PhoneBarTest {
    private val bar = Destination.phoneBar(Destination.DEFAULT_THIRD_TAB)
    private val menu = Destination.entries.filter { it !in bar }

    @Test
    fun `the phone bar is Today, Inbox, Upcoming and Search, then Menu`() {
        assertEquals(listOf(Destination.TODAY, Destination.INBOX, Destination.UPCOMING, Destination.SEARCH), bar)
    }

    @Test
    fun `Tasks, Notes and Map moved into the menu`() {
        listOf(Destination.TASKS, Destination.NOTES, Destination.MAP).forEach { assertTrue(it in menu) }
    }

    @Test
    fun `every screen is reachable from the bar or the menu for every choice of third tab`() {
        Destination.THIRD_TAB_CHOICES.forEach { third ->
            val shown = Destination.phoneBar(third)
            val hidden = Destination.entries.filter { it !in shown }
            assertEquals(Destination.entries.toSet(), (shown + hidden).toSet())
            assertTrue(shown.intersect(hidden.toSet()).isEmpty())
            assertFalse(third in hidden)
        }
    }

    @Test
    fun `the bar stays at four places plus the menu`() {
        Destination.THIRD_TAB_CHOICES.forEach { assertEquals(4, Destination.phoneBar(it).size) }
    }

    @Test
    fun `a stored third tab is read back and anything else gives Upcoming`() {
        assertEquals(Destination.MAP, Destination.thirdTabOf("MAP"))
        assertEquals(Destination.UPCOMING, Destination.thirdTabOf("SETTINGS"))
        assertEquals(Destination.UPCOMING, Destination.thirdTabOf(null))
    }

    @Test
    fun `tapping the setting walks the choices and wraps`() {
        var key = "UPCOMING"
        val seen = mutableListOf<String>()
        repeat(Destination.THIRD_TAB_CHOICES.size) {
            key = nextThirdTab(key)
            seen += key
        }
        assertEquals(listOf("TASKS", "NOTES", "MAP", "UPCOMING"), seen)
    }
}
