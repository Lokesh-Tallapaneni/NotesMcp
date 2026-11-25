package app.notesmcp.android.domain.outbox

import app.notesmcp.android.domain.model.ItemDetail
import app.notesmcp.android.domain.model.TaskStatus
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

class QueuedOverlayTest {
    private fun detail(done: Boolean = false, snoozed: String? = null, due: String? = null) = ItemDetail(
        id = "a",
        title = "T",
        body = "",
        bodyTruncated = false,
        isTask = true,
        done = done,
        status = if (done) TaskStatus.DONE else TaskStatus.OPEN,
        daysOverdue = 0,
        priority = null,
        dueAt = due,
        snoozedUntil = snoozed,
        projectId = null,
        projectName = null,
        tags = emptyList(),
        source = "local",
        externalUrl = "",
        createdAt = "2026-11-01T00:00:00+00:00",
        updatedAt = "2026-11-01T00:00:00+00:00",
        archived = false,
        placeholder = false,
        lastChange = null,
        children = emptyList(),
        waitsOn = emptyList(),
        holdsUp = emptyList(),
        progress = null,
        links = emptyList(),
        backlinks = emptyList()
    )

    private fun change(kind: ChangeKind, value: String? = null, id: String = "a") = QueuedChange(id, kind, value)

    @Test
    fun `nothing queued leaves the same object`() {
        val saved = detail()
        assertSame(saved, saved.withQueued(emptyList()))
    }

    @Test
    fun `complete reads as done and reopen as open`() {
        assertTrue(detail().withQueued(listOf(change(ChangeKind.COMPLETE))).done)
        assertEquals(TaskStatus.DONE, detail().withQueued(listOf(change(ChangeKind.COMPLETE))).status)
        val reopened = detail(done = true).withQueued(listOf(change(ChangeKind.REOPEN)))
        assertFalse(reopened.done)
        assertEquals(TaskStatus.OPEN, reopened.status)
    }

    @Test
    fun `snooze and unsnooze set and clear the snooze`() {
        assertEquals(
            "2026-11-20T09:00:00+00:00",
            detail().withQueued(listOf(change(ChangeKind.SNOOZE, "2026-11-20T09:00:00+00:00"))).snoozedUntil
        )
        assertNull(
            detail(snoozed = "2026-11-20T09:00:00+00:00").withQueued(listOf(change(ChangeKind.UNSNOOZE))).snoozedUntil
        )
    }

    @Test
    fun `due date changes apply`() {
        assertEquals(
            "2026-11-21T09:00:00+00:00",
            detail().withQueued(listOf(change(ChangeKind.SET_DUE, "2026-11-21T09:00:00+00:00"))).dueAt
        )
        assertNull(detail(due = "2026-11-21T09:00:00+00:00").withQueued(listOf(change(ChangeKind.CLEAR_DUE))).dueAt)
    }

    @Test
    fun `changes apply in order and only to their own item`() {
        val result = detail().withQueued(
            listOf(change(ChangeKind.COMPLETE), change(ChangeKind.REOPEN), change(ChangeKind.COMPLETE, id = "other"))
        )
        assertFalse(result.done)
    }
}
