package app.notesmcp.android.ui.designsystem.components

import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import org.junit.Assert.assertEquals
import org.junit.Test

/** A row's id ends its meta line in mono. */
class RowMetaPartsTest {
    @Test
    fun `a task row ends its meta line with the id`() {
        val parts = metaParts(RowContent("Pay rent", ItemStatus.OPEN, meta = listOf("Home", "High"), ref = "#3"))
        assertEquals(listOf(MetaPart("Home"), MetaPart("High"), MetaPart("#3", mono = true)), parts)
    }

    @Test
    fun `a row without an id has only its facts`() {
        val content = RowContent("Pay rent", ItemStatus.OPEN, meta = listOf("Home"))
        assertEquals(listOf(MetaPart("Home")), metaParts(content))
    }

    @Test
    fun `the flat row sets the id apart in mono after the due text and tags`() {
        val content =
            RowContent("Pay rent", ItemStatus.OVERDUE, meta = listOf("#bug"), due = "2 days overdue", ref = "#14")
        val text = rowText(content, sourceShown = false, pendingLabel = "Pending", sources = emptyMap())
        assertEquals("2 days overdue · #bug · #14", text.meta)
        assertEquals(listOf(text.meta.length - 3 until text.meta.length), text.monoRanges)
    }

    @Test
    fun `a flat row without an id has nothing in mono`() {
        val content = RowContent("Pay rent", ItemStatus.OPEN, meta = listOf("#bug"), due = "Due Fri 18 Dec")
        assertEquals(emptyList<IntRange>(), rowText(content, false, "Pending", emptyMap()).monoRanges)
    }
}
