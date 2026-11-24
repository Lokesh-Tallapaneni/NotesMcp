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
}
