package app.notesmcp.android.domain.reminder

import app.notesmcp.android.FIXED_NOW
import app.notesmcp.android.task
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ReminderPlannerTest {
    // FIXED_NOW is 2026-11-13T12:00:00Z.
    private fun plan(vararg tasks: app.notesmcp.android.domain.model.TaskSummary, shown: Set<String> = emptySet()) =
        ReminderPlanner.plan(tasks.toList(), FIXED_NOW, shown)

    @Test
    fun `a task due within the lead time is announced once`() {
        val due = "2026-11-13T12:10:00+00:00"
        val reminders = plan(task("a", "Call Sam", dueAt = due))
        assertEquals(listOf(Reminder("a@$due", "a", "Call Sam")), reminders)
        assertTrue(plan(task("a", dueAt = due), shown = setOf("a@$due")).isEmpty())
    }

    @Test
    fun `a task due later than the lead time waits`() {
        assertTrue(plan(task("a", dueAt = "2026-11-13T12:30:00+00:00")).isEmpty())
    }

    @Test
    fun `an overdue task is still announced for twelve hours and not after`() {
        assertEquals(1, plan(task("a", dueAt = "2026-11-13T01:00:00+00:00")).size)
        assertTrue(plan(task("a", dueAt = "2026-11-12T23:59:00+00:00")).isEmpty())
    }

    @Test
    fun `done pending and undated tasks are never announced`() {
        val due = "2026-11-13T12:00:00+00:00"
        assertTrue(plan(task("a", dueAt = due, done = true)).isEmpty())
        assertTrue(plan(task("b", dueAt = due, pending = true)).isEmpty())
        assertTrue(plan(task("c", dueAt = null)).isEmpty())
    }

    @Test
    fun `a moved due date is announced again because the key includes it`() {
        val first = "2026-11-13T11:50:00+00:00"
        val moved = "2026-11-13T12:05:00+00:00"
        val shown = setOf("a@$first")
        assertEquals(listOf("a@$moved"), plan(task("a", dueAt = moved), shown = shown).map { it.key })
    }

    @Test
    fun `an unreadable due date is skipped instead of crashing`() {
        assertTrue(plan(task("a", dueAt = "next friday")).isEmpty())
    }

    @Test
    fun `the earliest due task comes first and the offset is honoured`() {
        val later = task("later", dueAt = "2026-11-13T17:30:00+05:30")
        val earlier = task("earlier", dueAt = "2026-11-13T17:10:00+05:30")
        assertEquals(listOf("earlier", "later"), plan(later, earlier).map { it.itemId })
    }
}
