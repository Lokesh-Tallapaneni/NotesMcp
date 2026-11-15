package app.notesmcp.android.domain.task

import app.notesmcp.android.domain.model.Priority
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.task
import java.time.LocalDate
import org.junit.Assert.assertEquals
import org.junit.Test

class TaskSectionsTest {
    private val today = LocalDate.of(2026, 11, 13)

    private fun due(days: Long) = "${today.plusDays(days)}T09:00:00+00:00"

    private fun ids(sections: List<TaskSection>) = sections.map { section -> section.rows.map { it.id } }

    @Test
    fun `no grouping is one section holding everything in order`() {
        val rows = listOf(task("a"), task("b"))
        val sections = TaskSections.of(rows, TaskGroup.NONE, today)
        assertEquals(listOf(SectionKey.Everything), sections.map { it.key })
        assertEquals(listOf(listOf("a", "b")), ids(sections))
    }

    @Test
    fun `by project orders names alphabetically with no project last`() {
        val rows = listOf(
            task("a", project = "Zeta"),
            task("b"),
            task("c", project = "alpha"),
            task("d", project = "Zeta")
        )
        val sections = TaskSections.of(rows, TaskGroup.PROJECT, today)
        assertEquals(listOf("alpha", "Zeta", null), sections.map { (it.key as SectionKey.Project).name })
        assertEquals(listOf(listOf("c"), listOf("a", "d"), listOf("b")), ids(sections))
    }

    @Test
    fun `by status puts overdue first then open then waiting then done`() {
        val rows = listOf(
            task("done", done = true),
            task("wait", status = TaskStatus.WAITING),
            task("open"),
            task("late", status = TaskStatus.OVERDUE)
        )
        assertEquals(
            listOf(listOf("late"), listOf("open"), listOf("wait"), listOf("done")),
            ids(TaskSections.of(rows, TaskGroup.STATUS, today))
        )
    }

    @Test
    fun `by due splits into the five date buckets in order and skips empty ones`() {
        val rows = listOf(
            task("none"),
            task("later", dueAt = due(30)),
            task("week", dueAt = due(3)),
            task("today", dueAt = due(0)),
            task("late", dueAt = due(-2))
        )
        val sections = TaskSections.of(rows, TaskGroup.DUE, today)
        assertEquals(
            listOf(DueBucket.OVERDUE, DueBucket.TODAY, DueBucket.THIS_WEEK, DueBucket.LATER, DueBucket.NO_DATE),
            sections.map { (it.key as SectionKey.Due).bucket }
        )
        assertEquals(
            listOf("week"),
            TaskSections.of(listOf(task("week", dueAt = due(3))), TaskGroup.DUE, today).flatMap { s ->
                s.rows.map { it.id }
            }
        )
    }

    @Test
    fun `ordering by due puts dated tasks first and undated last`() {
        val tasks = listOf(task("none"), task("later", dueAt = due(9)), task("soon", dueAt = due(1)))
        val ordered = TaskFilters.apply(tasks, TaskQuery(order = TaskOrder.DUE), today)
        assertEquals(listOf("soon", "later", "none"), ordered.map { it.id })
    }

    @Test
    fun `ordering by priority puts urgent first and unprioritised last`() {
        val base = task("x")
        val tasks = listOf(
            base.copy(id = "none"),
            base.copy(id = "low", priority = Priority.LOW),
            base.copy(id = "urgent", priority = Priority.URGENT)
        )
        val ordered = TaskFilters.apply(tasks, TaskQuery(order = TaskOrder.PRIORITY), today)
        assertEquals(listOf("urgent", "low", "none"), ordered.map { it.id })
    }

    @Test
    fun `ordering by title ignores case and done tasks still come last`() {
        val tasks = listOf(task("b", "banana"), task("a", "Apple", done = true), task("c", "cherry"))
        val ordered = TaskFilters.apply(tasks, TaskQuery(showDone = true, order = TaskOrder.TITLE), today)
        assertEquals(listOf("b", "c", "a"), ordered.map { it.id })
    }

    @Test
    fun `assigned to me keeps only tasks assigned to the signed in person`() {
        val tasks = listOf(task("a").copy(assignedToMe = true), task("b"), task("c").copy(assignedToMe = true))
        val mine = TaskFilters.apply(tasks, TaskQuery(mine = true), today)
        assertEquals(listOf("a", "c"), mine.map { it.id })
        assertEquals(3, TaskFilters.apply(tasks, TaskQuery(), today).size)
    }

    @Test
    fun `mine is saved with a view and read back`() {
        val query = TaskQuery(mine = true)
        assertEquals("true", SavedViews.stateOf(query)["mine"])
        assertEquals(query, SavedViews.queryOf(SavedViews.stateOf(query)))
        assertEquals(false, SavedViews.queryOf(mapOf("tab" to "all")).mine)
    }
}
