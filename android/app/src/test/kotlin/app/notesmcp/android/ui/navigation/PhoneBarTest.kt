package app.notesmcp.android.ui.navigation

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PhoneBarTest {
    private val bar = Destination.phoneBar()
    private val menu = Destination.menuGroups().flatMap { it.destinations } + Destination.MENU_PINNED

    @Test
    fun `the phone bar is Today, Inbox, Tasks and Notes, then Menu`() {
        assertEquals(listOf(Destination.TODAY, Destination.INBOX, Destination.TASKS, Destination.NOTES), bar)
    }

    @Test
    fun `Search, Upcoming and Map live in the menu`() {
        listOf(Destination.SEARCH, Destination.UPCOMING, Destination.MAP).forEach { assertTrue(it.name, it in menu) }
    }

    @Test
    fun `every screen is reachable from the bar or the menu exactly once`() {
        val all = bar + menu
        assertEquals(Destination.entries.toSet(), all.toSet())
        assertEquals(all.size, all.toSet().size)
    }

    @Test
    fun `a key without admin scope is not offered Agents, which it can never load`() {
        val menu = Destination.menuGroups(canAdmin = false).flatMap { it.destinations }
        assertFalse(Destination.AGENTS in menu)
        assertFalse(Destination.AGENTS in Destination.reachable(canAdmin = false))
        assertTrue(Destination.AGENTS in Destination.reachable(canAdmin = true))
        assertTrue(Destination.ACTIVITY in menu)
    }

    @Test
    fun `chosen tabs are drawn in the Menu's order and leave the Menu`() {
        val chosen = Destination.phoneBar(listOf("upcoming", "review", "today"))
        assertEquals(listOf(Destination.TODAY, Destination.REVIEW, Destination.UPCOMING), chosen)
        val menu = Destination.menuGroups(bar = chosen).flatMap { it.destinations }
        assertEquals(listOf(Destination.INBOX, Destination.TASKS, Destination.NOTES, Destination.SEARCH), menu.take(4))
        assertEquals(Destination.entries.toSet(), (chosen + menu + Destination.MENU_PINNED).toSet())
        assertEquals((chosen + menu).size, (chosen + menu).toSet().size)
    }

    @Test
    fun `a tab this key cannot open, or one a newer server named, is left off the bar`() {
        assertEquals(listOf(Destination.TODAY), Destination.phoneBar(listOf("agents", "today"), canAdmin = false))
        assertEquals(listOf(Destination.NOTES), Destination.phoneBar(listOf("notes", "calendar")))
        assertEquals(bar, Destination.phoneBar(listOf("agents"), canAdmin = false))
    }

    @Test
    fun `Review and Agents badge Menu only while they are behind it`() {
        val counts = app.notesmcp.android.domain.model.NavCounts(0, 0, 0, 0, 0, review = 2, agents = 3)
        assertEquals(5, menuBadge(counts))
        assertEquals(3, menuBadge(counts, Destination.phoneBar(listOf("today", "review"))))
    }

    @Test
    fun `the menu groups follow the web sidebar and Settings is pinned`() {
        val groups = Destination.menuGroups()
        assertEquals(listOf(Destination.REVIEW, Destination.UPCOMING, Destination.SEARCH), groups[0].destinations)
        assertEquals(
            listOf(
                Destination.PROJECTS,
                Destination.RECORDS,
                Destination.TREE,
                Destination.MAP,
                Destination.INSIGHTS,
                Destination.TAGS
            ),
            groups[1].destinations
        )
        assertEquals(
            listOf(Destination.ACTIVITY, Destination.AGENTS, Destination.SOURCES, Destination.ARCHIVE),
            groups[2].destinations
        )
        assertEquals(Destination.SETTINGS, Destination.MENU_PINNED)
    }
}
