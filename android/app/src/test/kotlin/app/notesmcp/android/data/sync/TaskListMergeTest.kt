package app.notesmcp.android.data.sync

import app.notesmcp.android.data.remote.dto.TaskListDto
import app.notesmcp.android.data.remote.dto.TaskRowDto
import app.notesmcp.android.domain.task.TaskListLimits
import app.notesmcp.android.domain.task.TaskTab
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TaskListMergeTest {
    private fun row(
        id: String,
        done: Boolean = false
    ) = TaskRowDto(id, id, if (done) "done" else "open", done = done, source = "local")

    /** [truncated]: the server has a next page of this list. */
    private fun list(rows: List<TaskRowDto>, doneTotal: Int = 0, truncated: Boolean = false) =
        TaskListDto(rows, doneTotal = doneTotal, nextCursor = "next".takeIf { truncated })

    @Test
    fun `open tasks come from their own answer, so done rows cannot crowd them out`() {
        val open = list(listOf(row("o1"), row("o2")), doneTotal = 3)
        val withDone = list(
            listOf(row("d1", done = true), row("d2", done = true), row("o1")),
            doneTotal = 3,
            truncated = true
        )
        val merged = mergeTaskLists(open, withDone)
        assertEquals(listOf("o1", "o2", "d1", "d2"), merged.rows.map { it.id })
        // Every open task is here: capped done rows are not a cut-off list (their total is still counted).
        assertFalse(merged.limits.truncated)
        assertEquals(3, merged.limits.doneTotal)
    }

    @Test
    fun `every done task listed means the list is whole`() {
        val merged = mergeTaskLists(list(listOf(row("o1")), doneTotal = 1), list(listOf(row("d1", done = true))))
        assertEquals(TaskListLimits(doneTotal = 1, truncated = false), merged.limits)
    }

    @Test
    fun `an open answer the server cut marks the list cut`() {
        val merged = mergeTaskLists(list(listOf(row("o1")), truncated = true), null)
        assertTrue(merged.limits.truncated)
    }

    @Test
    fun `no done tasks needs no second answer`() {
        val merged = mergeTaskLists(list(listOf(row("o1"), row("x", done = true))), null)
        assertEquals(listOf("o1"), merged.rows.map { it.id })
        assertFalse(merged.limits.truncated)
    }

    @Test
    fun `a done row repeated in the second answer is kept once`() {
        val withDone = list(listOf(row("d1", done = true), row("d1", done = true)))
        assertEquals(listOf("d1"), mergeTaskLists(list(emptyList(), doneTotal = 1), withDone).rows.map { it.id })
    }

    @Test
    fun `the limits survive being stored`() {
        val limits = TaskListLimits(doneTotal = 2500, truncated = true)
        assertEquals(limits, decodeLimits(encodeLimits(limits)))
        assertNull(decodeLimits(null))
    }

    @Test
    fun `the server's tab counts are kept by tab and survive being stored, unknown tabs dropped`() {
        val open = TaskListDto(
            listOf(row("o1")),
            nextCursor = "next",
            tabCounts = mapOf("all" to 2612, "overdue" to 340, "someday" to 1)
        )
        val limits = mergeTaskLists(open, null).limits
        assertEquals(mapOf(TaskTab.ALL_OPEN to 2612, TaskTab.OVERDUE to 340), limits.tabCounts)
        assertEquals(limits, decodeLimits(encodeLimits(limits)))
    }

    @Test
    fun `limits stored before tab counts existed still read`() {
        assertEquals(TaskListLimits(5, false), decodeLimits("""{"doneTotal":5,"truncated":false}"""))
    }
}
