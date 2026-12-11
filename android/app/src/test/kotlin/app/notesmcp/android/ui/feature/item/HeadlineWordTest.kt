package app.notesmcp.android.ui.feature.item

import app.notesmcp.android.domain.model.ItemDetail
import app.notesmcp.android.domain.model.TaskStatus
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class HeadlineWordTest {
    private val stamp = "2026-11-13T18:38:27+00:00"

    private fun detail(isTask: Boolean, done: Boolean = false, status: TaskStatus? = null) = ItemDetail(
        id = "item1", title = "Title", body = "Body", bodyTruncated = false, isTask = isTask, done = done,
        status = status, daysOverdue = 3, priority = null, dueAt = null, snoozedUntil = null, projectId = null,
        projectName = null, tags = emptyList(), source = "local", externalUrl = "", createdAt = stamp,
        updatedAt = stamp, archived = false, placeholder = false, lastChange = null, children = emptyList(),
        waitsOn = emptyList(), holdsUp = emptyList(), progress = null, links = emptyList(), backlinks = emptyList()
    )

    @Test
    fun `a note's status line adds no word, since the page title already says Note`() {
        assertNull(headlineWord(detail(isTask = false)))
    }

    @Test
    fun `a task's status line says how it stands`() {
        assertEquals(HeadlineWord.OPEN, headlineWord(detail(isTask = true)))
        assertEquals(HeadlineWord.DONE, headlineWord(detail(isTask = true, done = true)))
        assertEquals(HeadlineWord.OVERDUE, headlineWord(detail(isTask = true, status = TaskStatus.OVERDUE)))
        assertEquals(HeadlineWord.WAITING, headlineWord(detail(isTask = true, status = TaskStatus.WAITING)))
    }
}
