package app.notesmcp.android.ui.feature.item

import app.notesmcp.android.domain.model.LinkInfo
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import org.junit.Assert.assertEquals
import org.junit.Test

class LinkStatusTest {
    private fun link(isTask: Boolean?, done: Boolean?) = LinkInfo("i1", "Runbook", "references", "local", isTask, done)

    @Test
    fun `a link shows the task circle, the done circle or the note page, like the web`() {
        assertEquals(ItemStatus.OPEN, linkStatus(link(isTask = true, done = false)))
        assertEquals(ItemStatus.DONE, linkStatus(link(isTask = true, done = true)))
        assertEquals(ItemStatus.NOTE, linkStatus(link(isTask = false, done = false)))
    }

    @Test
    fun `a link to an item that is gone shows that it cannot be seen`() {
        assertEquals(ItemStatus.PLACEHOLDER, linkStatus(link(isTask = null, done = null)))
    }
}
