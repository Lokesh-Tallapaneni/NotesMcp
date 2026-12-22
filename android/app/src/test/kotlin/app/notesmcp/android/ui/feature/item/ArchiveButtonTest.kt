package app.notesmcp.android.ui.feature.item

import app.notesmcp.android.domain.model.ItemDetail
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** An open task's Archive is in More so its four buttons fit one line; elsewhere it stays a button. */
class ArchiveButtonTest {
    private val stamp = "2026-11-13T18:38:27+00:00"

    private fun detail(isTask: Boolean, done: Boolean = false, archived: Boolean = false) = ItemDetail(
        id = "item1", title = "Title", body = "", bodyTruncated = false, isTask = isTask, done = done,
        status = null, daysOverdue = 0, priority = null, dueAt = null, snoozedUntil = null, projectId = null,
        projectName = null, tags = emptyList(), source = "local", externalUrl = "", createdAt = stamp,
        updatedAt = stamp, archived = archived, placeholder = false, lastChange = null, children = emptyList(),
        waitsOn = emptyList(), holdsUp = emptyList(), progress = null, links = emptyList(), backlinks = emptyList()
    )

    @Test
    fun `an open task archives from More`() {
        assertFalse(archiveIsAButton(detail(isTask = true)))
    }

    @Test
    fun `a note, a done task and an archived task keep the button`() {
        assertTrue(archiveIsAButton(detail(isTask = false)))
        assertTrue(archiveIsAButton(detail(isTask = true, done = true)))
        assertTrue(archiveIsAButton(detail(isTask = true, archived = true)))
    }
}
