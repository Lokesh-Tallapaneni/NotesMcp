package app.notesmcp.android.ui.feature.item

import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.model.ItemDetail
import org.junit.Assert.assertEquals
import org.junit.Test

class EditForTest {
    private val stamp = "2026-11-13T18:38:27+00:00"

    private fun detail(bodyTruncated: Boolean = false) = ItemDetail(
        id = "item1", title = "Title", body = "Body", bodyTruncated = bodyTruncated, isTask = true, done = false,
        status = null, daysOverdue = 0, priority = null, dueAt = null, snoozedUntil = null, projectId = null,
        projectName = null, tags = emptyList(), source = "local", externalUrl = "", createdAt = stamp,
        updatedAt = stamp, archived = false, placeholder = false, lastChange = null, children = emptyList(),
        waitsOn = emptyList(), holdsUp = emptyList(), progress = null, links = emptyList(), backlinks = emptyList()
    )

    @Test
    fun `a changed title and body are sent together so neither is lost`() {
        assertEquals(
            ItemAction.EditTitleAndBody("New title", "New body", stamp),
            editFor(detail(), "New title", "New body")
        )
    }

    @Test
    fun `only the body changed sends only the body`() {
        assertEquals(ItemAction.EditBody("New body", stamp), editFor(detail(), "Title", "New body"))
    }

    @Test
    fun `only the title changed sends only the title`() {
        assertEquals(ItemAction.Rename("New title", stamp), editFor(detail(), "New title", "Body"))
    }

    @Test
    fun `a body that was cut short is never sent back, only the title`() {
        assertEquals(
            ItemAction.Rename("New title", stamp),
            editFor(detail(bodyTruncated = true), "New title", "shown part of the body, edited")
        )
    }
}
