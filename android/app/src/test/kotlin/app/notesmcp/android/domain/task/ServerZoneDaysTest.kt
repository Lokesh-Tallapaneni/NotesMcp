package app.notesmcp.android.domain.task

import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.domain.note.NoteGroup
import app.notesmcp.android.domain.note.NoteGroups
import app.notesmcp.android.task
import java.time.LocalDate
import java.time.ZoneId
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** 20:00Z on the 23rd is 01:30 on the 24th in Kolkata: every day rule must agree with the server's day. */
class ServerZoneDaysTest {
    private val kolkata = ZoneId.of("Asia/Kolkata")
    private val serverToday = LocalDate.of(2026, 11, 24)
    private val lateUtc = task("late", dueAt = "2026-11-23T20:00:00+00:00")
    private val earlyLocal = task("early", dueAt = "2026-11-24T01:00:00+05:30")

    @Test
    fun `a task due at 20_00Z is due today on a Kolkata server`() {
        val query = TaskQuery(tab = TaskTab.DUE_TODAY)
        assertEquals(listOf("late"), TaskFilters.apply(listOf(lateUtc), query, serverToday, kolkata).map { it.id })
        assertEquals(1, TaskFilters.tabCounts(listOf(lateUtc), serverToday, kolkata)[TaskTab.DUE_TODAY])
    }

    @Test
    fun `read in the offset it was written in, the same task is not due today`() {
        val query = TaskQuery(tab = TaskTab.DUE_TODAY)
        assertTrue(TaskFilters.apply(listOf(lateUtc), query, serverToday).isEmpty())
    }

    @Test
    fun `grouping by due puts it under Today, not Overdue`() {
        val zoned = TaskSections.of(listOf(lateUtc), TaskGroup.DUE, serverToday, kolkata)
        assertEquals(SectionKey.Due(DueBucket.TODAY), zoned.single().key)
        val unzoned = TaskSections.of(listOf(lateUtc), TaskGroup.DUE, serverToday)
        assertEquals(SectionKey.Due(DueBucket.OVERDUE), unzoned.single().key)
    }

    @Test
    fun `sorting by due compares server days`() {
        val query = TaskQuery(order = TaskOrder.DUE)
        val tasks = listOf(earlyLocal, lateUtc)
        assertEquals(listOf("early", "late"), TaskFilters.apply(tasks, query, serverToday, kolkata).map { it.id })
        assertEquals(listOf("late", "early"), TaskFilters.apply(tasks, query, serverToday).map { it.id })
    }

    private fun note(updatedAt: String) = NoteSummary("n", "n", "", updatedAt, "local", false, false, false)

    @Test
    fun `a note changed at 20_00Z yesterday is in Today on a Kolkata server`() {
        val notes = listOf(note("2026-11-23T20:00:00+00:00"))
        assertEquals(NoteGroup.TODAY, NoteGroups.group(notes, serverToday, kolkata).single().first)
        assertEquals(NoteGroup.THIS_WEEK, NoteGroups.group(notes, serverToday).single().first)
    }
}
