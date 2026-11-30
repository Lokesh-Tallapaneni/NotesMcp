package app.notesmcp.android.domain.task

import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import java.time.LocalDate
import org.junit.Assert.assertEquals
import org.junit.Test

class TaskFiltersTest {
    private val today = LocalDate.of(2026, 11, 13)

    private fun task(
        id: String,
        title: String = id,
        status: TaskStatus = TaskStatus.OPEN,
        dueAt: String? = null,
        done: Boolean = false,
        project: String? = null,
        tags: List<String> = emptyList()
    ) = TaskSummary(
        id = id,
        title = title,
        status = status,
        daysOverdue = 0,
        dueAt = dueAt,
        done = done,
        projectName = project,
        source = "local",
        tags = tags,
        priority = null,
        waitingOn = 0,
        holdsUp = 0,
        pending = false
    )

    private val tasks = listOf(
        task(
            "a",
            "Reconcile refunds",
            TaskStatus.OVERDUE,
            "2026-11-08T17:00:00+05:30",
            project = "Payments",
            tags = listOf("backend")
        ),
        task(
            "b",
            "Ship screenshots",
            TaskStatus.OPEN,
            "2026-11-13T17:00:00+05:30",
            project = "Launch",
            tags = listOf("design")
        ),
        task("c", "Load test", TaskStatus.WAITING, "2026-11-20T09:00:00+05:30", project = "Payments"),
        task("d", "Call the bank"),
        task("e", "Old chore", TaskStatus.DONE, done = true)
    )

    private fun ids(query: TaskQuery) = TaskFilters.apply(tasks, query, today).map { it.id }

    @Test
    fun `all open lists every open task and hides done by default`() {
        assertEquals(listOf("a", "b", "c", "d"), ids(TaskQuery()))
    }

    @Test
    fun `show done adds done tasks after the open ones`() {
        assertEquals(listOf("a", "b", "c", "d", "e"), ids(TaskQuery(showDone = true)))
    }

    @Test
    fun `done tasks only appear on the all open tab`() {
        assertEquals(listOf("a"), ids(TaskQuery(TaskTab.OVERDUE, showDone = true)))
    }

    @Test
    fun `each tab picks its tasks`() {
        assertEquals(listOf("a"), ids(TaskQuery(TaskTab.OVERDUE)))
        assertEquals(listOf("b"), ids(TaskQuery(TaskTab.DUE_TODAY)))
        assertEquals(listOf("c"), ids(TaskQuery(TaskTab.WAITING)))
        assertEquals(listOf("d"), ids(TaskQuery(TaskTab.NO_DUE)))
    }

    @Test
    fun `due today uses the day the server wrote`() {
        val late = task("x", dueAt = "2026-11-13T23:59:00+05:30")
        assertEquals(listOf("x"), TaskFilters.apply(listOf(late), TaskQuery(TaskTab.DUE_TODAY), today).map { it.id })
    }

    @Test
    fun `text matches title or project ignoring case`() {
        assertEquals(listOf("a"), ids(TaskQuery(text = "REFUNDS")))
        assertEquals(listOf("a", "c"), ids(TaskQuery(text = "payments")))
    }

    @Test
    fun `hash words match tags only`() {
        assertEquals(listOf("a"), ids(TaskQuery(text = "#back")))
        assertEquals(emptyList<String>(), ids(TaskQuery(text = "#refunds")))
    }

    @Test
    fun `every word has to match`() {
        assertEquals(listOf("a"), ids(TaskQuery(text = "payments #backend")))
        assertEquals(emptyList<String>(), ids(TaskQuery(text = "payments #design")))
    }

    @Test
    fun `a lone hash matches nothing and blank text matches all`() {
        assertEquals(emptyList<String>(), ids(TaskQuery(text = "#")))
        assertEquals(listOf("a", "b", "c", "d"), ids(TaskQuery(text = "   ")))
    }

    @Test
    fun `tab counts ignore text and done tasks`() {
        val counts = TaskFilters.tabCounts(tasks, today)
        assertEquals(4, counts[TaskTab.ALL_OPEN])
        assertEquals(1, counts[TaskTab.OVERDUE])
        assertEquals(1, counts[TaskTab.DUE_TODAY])
        assertEquals(1, counts[TaskTab.WAITING])
        assertEquals(1, counts[TaskTab.NO_DUE])
    }

    @Test
    fun `totals split open and done`() {
        assertEquals(TaskTotals(open = 4, done = 1), TaskFilters.totals(tasks))
    }

    @Test
    fun `the done total comes from the server when it says how many there are`() {
        assertEquals(TaskTotals(open = 4, done = 900), TaskFilters.totals(tasks, TaskListLimits(900, truncated = true)))
    }

    @Test
    fun `a cut list takes tab and open counts from the server and keeps the listed figure`() {
        val limits = TaskListLimits(
            900,
            truncated = true,
            tabCounts = mapOf(
                TaskTab.ALL_OPEN to 2612,
                TaskTab.OVERDUE to 340
            )
        )
        val counts = TaskFilters.tabCounts(tasks, today, limits = limits)
        assertEquals(2612, counts[TaskTab.ALL_OPEN])
        assertEquals(340, counts[TaskTab.OVERDUE])
        assertEquals(1, counts[TaskTab.DUE_TODAY])
        assertEquals(TaskTotals(open = 2612, done = 900, listed = 4), TaskFilters.totals(tasks, limits))
    }

    @Test
    fun `a whole list keeps its own live counts even when the server sent some`() {
        val limits = TaskListLimits(1, truncated = false, tabCounts = mapOf(TaskTab.ALL_OPEN to 99))
        assertEquals(4, TaskFilters.tabCounts(tasks, today, limits = limits)[TaskTab.ALL_OPEN])
        assertEquals(4, TaskFilters.totals(tasks, limits).open)
    }

    @Test
    fun `mine is what a source marks as mine or a local task under my name, in any case`() {
        val local = tasks.first().copy(assignedToMe = false, assignee = " Sam Lee ")
        val synced = tasks.first().copy(id = "s", assignedToMe = true, assignee = null)
        val other = tasks.first().copy(id = "o", assignedToMe = false, assignee = "Priya")
        assertEquals(true, local.isMine("sam lee"))
        assertEquals(false, local.isMine(""))
        assertEquals(true, synced.isMine(null))
        assertEquals(false, other.isMine("Sam Lee"))
        val shown = TaskFilters.apply(listOf(local, synced, other), TaskQuery(mine = true), today, myName = "Sam Lee")
        assertEquals(listOf(local.id, "s"), shown.map { it.id })
    }
}
