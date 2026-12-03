package app.notesmcp.android.ui.navigation

import app.notesmcp.android.domain.model.InboxContent
import app.notesmcp.android.domain.model.NavCounts
import app.notesmcp.android.domain.model.SourceSummary
import app.notesmcp.android.task
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class InboxBadgeTest {
    private val counts = NavCounts(inbox = 7, tasks = 3, notes = 2, today = 1, sourcesAttention = 1)
    private val failing = SourceSummary("github", "", true, 0, "red", "token expired", false, null)

    @Test
    fun `the badge counts the rows the Inbox list shows`() {
        val list = InboxContent(changes = emptyList(), sources = listOf(failing), due = listOf(task("a"), task("b")))
        assertEquals(3, inboxBadge(counts, list)?.inbox)
        assertEquals(counts.tasks, inboxBadge(counts, list)?.tasks)
    }

    @Test
    fun `an empty list means no badge, whatever the server counted`() {
        assertEquals(0, inboxBadge(counts, InboxContent(emptyList(), emptyList(), emptyList()))?.inbox)
    }

    @Test
    fun `before the list was ever read the server's figure stands in`() {
        assertEquals(7, inboxBadge(counts, null)?.inbox)
        assertNull(inboxBadge(null, null))
    }

    @Test
    fun `the Menu badge is the number of changes waiting for review`() {
        assertEquals(4, menuBadge(counts.copy(review = 4)))
        assertEquals(0, menuBadge(counts))
        assertEquals(0, menuBadge(null))
    }

    @Test
    fun `the Inbox list leaves the review count alone`() {
        val list = InboxContent(emptyList(), emptyList(), emptyList())
        assertEquals(4, inboxBadge(counts.copy(review = 4), list)?.review)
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
