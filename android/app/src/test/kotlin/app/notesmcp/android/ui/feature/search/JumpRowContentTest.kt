package app.notesmcp.android.ui.feature.search

import app.notesmcp.android.R
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.domain.model.PaletteEntry
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** Jump rows say what they are: a task's status, a note, or a project or tag by its icon, never all "Note". */
class JumpRowContentTest {
    private fun entry(kind: String, id: String? = "i1") = PaletteEntry(kind, id, "Ledger", "local", "/x")

    private val doneTask = NoteSummary("i1", "Ledger", "", "2026-12-01T09:00:00Z", "local", true, true, false)

    @Test
    fun `a task reads open, or done when the results say so`() {
        assertEquals(ItemStatus.OPEN, entry("item").rowContent(emptyList()).status)
        assertEquals(ItemStatus.DONE, entry("item").rowContent(listOf(doneTask)).status)
    }

    @Test
    fun `an item's source is a source tag, not meta text, so one source shows nothing`() {
        val row = entry("item").rowContent(emptyList())
        assertEquals("local", row.source)
        assertEquals(emptyList<String>(), row.meta)
    }

    @Test
    fun `a note is a note`() {
        val row = entry("note").rowContent(emptyList())
        assertEquals(ItemStatus.NOTE, row.status)
        assertNull(row.iconRes)
    }

    @Test
    fun `a project or tag shows its icon instead of an item status`() {
        assertEquals(R.drawable.ic_projects, entry("project").rowContent(emptyList()).iconRes)
        assertEquals(R.drawable.ic_tags, entry("tag", id = null).rowContent(emptyList()).iconRes)
    }
}
