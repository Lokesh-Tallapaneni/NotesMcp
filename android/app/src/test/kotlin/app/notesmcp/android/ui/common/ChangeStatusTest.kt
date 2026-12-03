package app.notesmcp.android.ui.common

import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.domain.model.DiffLine
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import org.junit.Assert.assertEquals
import org.junit.Test

class ChangeStatusTest {
    private fun change(op: String, vararg lines: DiffLine) = ChangeEntry(
        1, "i1", "Pay rent", "local", op, "agent", "2026-11-23T10:00:00+00:00", lines.toList(), true, null, false, null
    )

    @Test
    fun `a change only a task can have shows the task ring`() {
        assertEquals(ItemStatus.OPEN, changeStatus(change("set_due", DiffLine("due_at", null, "2026-11-27"))))
    }

    @Test
    fun `a change that completed the task shows it done`() {
        assertEquals(ItemStatus.DONE, changeStatus(change("mark_done", DiffLine("done", "false", "true"))))
    }

    @Test
    fun `a change that says nothing about the kind keeps the note page`() {
        assertEquals(ItemStatus.NOTE, changeStatus(change("set_body", DiffLine("body", "a", "b"))))
    }

    @Test
    fun `the server saying a created item is a task wins over guessing`() {
        val created = change("add_item", DiffLine("__created__", null, "Book dentist"))
        assertEquals(ItemStatus.NOTE, changeStatus(created))
        assertEquals(ItemStatus.OPEN, changeStatus(created.copy(isTask = true)))
        assertEquals(ItemStatus.NOTE, changeStatus(created.copy(isTask = false)))
    }

    @Test
    fun `a task is a ring and a note the page, whatever the operation`() {
        val edit = change("set_body", DiffLine("body", "a", "b"))
        assertEquals(ItemStatus.OPEN, changeStatus(edit.copy(isTask = true)))
        assertEquals(ItemStatus.NOTE, changeStatus(edit.copy(isTask = false)))
    }

    @Test
    fun `null or absent falls back to reading the change`() {
        assertEquals(ItemStatus.OPEN, changeStatus(change("set_due", DiffLine("due_at", null, "2026-11-27"))))
        assertEquals(ItemStatus.NOTE, changeStatus(change("set_body", DiffLine("body", "a", "b"))))
    }
}
