package app.notesmcp.android.domain.task

import app.notesmcp.android.task
import org.junit.Assert.assertEquals
import org.junit.Assert.assertSame
import org.junit.Test

class TaskSearchMergeTest {
    private val a = task("a")
    private val b = task("b")
    private val far = task("far")
    private val local = listOf(a, b)
    private val loaded = setOf("a", "b", "c")

    private fun page(text: String, vararg rows: String) =
        TaskSearchPage(text, rows.map { task(it) }, rows.size, emptyMap(), null)

    private fun asked(text: String) = TaskServerQuery(text)

    @Test
    fun `the same ids from the server leave the list untouched`() {
        val merged = TaskSearchMerge.merge(local, loaded, page("led", "b", "a"), asked("led")) { true }
        assertSame(local, merged.rows)
        assertEquals(0, merged.fromServer)
    }

    @Test
    fun `matches the phone does not hold are appended after its own`() {
        val merged = TaskSearchMerge.merge(local, loaded, page("led", "a", "far", "b"), asked("led")) { true }
        assertEquals(listOf(a, b, far), merged.rows)
        assertEquals(1, merged.fromServer)
    }

    @Test
    fun `a loaded task the phone did not match is not brought back by the server`() {
        val merged = TaskSearchMerge.merge(local, loaded, page("led", "c"), asked("led")) { true }
        assertSame(local, merged.rows)
    }

    @Test
    fun `an answer for an older text is ignored`() {
        assertSame(local, TaskSearchMerge.merge(local, loaded, page("le", "far"), asked("led")) { true }.rows)
    }

    @Test
    fun `no text keeps the full list and the tab rules still apply to extras`() {
        assertSame(local, TaskSearchMerge.merge(local, loaded, page("led", "far"), null) { true }.rows)
        assertSame(local, TaskSearchMerge.merge(local, loaded, page("led", "far"), asked("led")) { false }.rows)
    }

    @Test
    fun `a tab answer adds the tab's tasks the phone does not hold, and only for that tab`() {
        val overdue = TaskSearchPage("", listOf(task("late")), 1, emptyMap(), null, tab = TaskTab.OVERDUE)
        val merged = TaskSearchMerge.merge(local, loaded, overdue, TaskServerQuery("", TaskTab.OVERDUE)) { true }
        assertEquals(listOf(a, b, task("late")), merged.rows)
        assertSame(
            local,
            TaskSearchMerge.merge(local, loaded, overdue, TaskServerQuery("", TaskTab.WAITING)) {
                true
            }.rows
        )
    }
}
