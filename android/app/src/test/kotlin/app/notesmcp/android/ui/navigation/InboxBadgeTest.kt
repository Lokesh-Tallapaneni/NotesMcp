package app.notesmcp.android.ui.navigation

import app.notesmcp.android.domain.model.NavCounts
import org.junit.Assert.assertEquals
import org.junit.Test

class InboxBadgeTest {
    private val counts = NavCounts(inbox = 7, tasks = 3, notes = 2, today = 1, sourcesAttention = 1)

    @Test
    fun `the Menu badge is the number of changes waiting for review`() {
        assertEquals(4, menuBadge(counts.copy(review = 4)))
        assertEquals(0, menuBadge(counts))
        assertEquals(0, menuBadge(null))
    }

    @Test
    fun `only the counts that need you carry a badge`() {
        val all = counts.copy(review = 3)
        assertEquals(1, badgeCount(Destination.TODAY, all))
        assertEquals(7, badgeCount(Destination.INBOX, all))
        assertEquals(3, badgeCount(Destination.REVIEW, all))
        assertEquals(1, badgeCount(Destination.SOURCES, all))
    }

    @Test
    fun `Tasks and Notes count everything, so they carry no badge`() {
        assertEquals(0, badgeCount(Destination.TASKS, counts))
        assertEquals(0, badgeCount(Destination.NOTES, counts))
        assertEquals(0, badgeCount(Destination.TASKS, null))
    }
}
