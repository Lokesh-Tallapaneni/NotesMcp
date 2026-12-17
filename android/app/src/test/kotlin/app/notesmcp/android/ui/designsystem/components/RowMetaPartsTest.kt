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
}
