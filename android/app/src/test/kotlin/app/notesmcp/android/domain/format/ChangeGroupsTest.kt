package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.ChangeEntry
import java.time.ZoneOffset
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ChangeGroupsTest {
    private fun change(
        id: Long,
        op: String = "add_item",
        actor: String = "claude",
        at: String = "2026-11-23T10:00:00+00:00",
        refused: Boolean = false
    ) = ChangeEntry(id, "i$id", "Item $id", "local", op, actor, at, emptyList(), true, null, refused, null)

    private fun group(changes: List<ChangeEntry>, undoable: (ChangeEntry) -> Boolean = { false }) =
        ChangeGroups.group(changes, ZoneOffset.UTC, undoable)

    @Test
    fun `more than three identical changes in a row become one line`() {
        val lines = group(List(6) { change(it.toLong()) })
        assertEquals(1, lines.size)
        assertEquals(6, (lines.single() as ChangeLine.Repeated).entries.size)
    }

    @Test
    fun `three or fewer stay as they are`() {
        val lines = group(List(3) { change(it.toLong()) })
        assertTrue(lines.all { it is ChangeLine.Single })
        assertEquals(3, lines.size)
    }

    @Test
    fun `a different actor, operation or day ends the run`() {
        val lines = group(
            List(4) { change(it.toLong()) } +
                List(4) { change(10L + it, actor = "codex") } +
                List(4) { change(20L + it, op = "mark_done") } +
                List(4) { change(30L + it, at = "2026-11-22T10:00:00+00:00") }
        )
        assertEquals(4, lines.size)
        assertTrue(lines.all { it is ChangeLine.Repeated })
    }

    @Test
    fun `the day is the day in the server zone`() {
        val late = change(1, at = "2026-11-23T23:30:00+00:00")
        val early = change(2, at = "2026-11-24T00:30:00+00:00")
        val sameDayIn = ChangeGroups.group(List(4) { late } + List(4) { early }, ZoneOffset.ofHours(2))
        assertEquals(1, sameDayIn.size)
    }

    @Test
    fun `a change that can still be undone is never grouped`() {
        val changes = List(6) { change(it.toLong()) }
        val lines = group(changes) { true }
        assertEquals(6, lines.size)
        assertTrue(lines.all { it is ChangeLine.Single })
    }

    @Test
    fun `a refused write is never grouped`() {
        val lines = group(List(5) { change(it.toLong(), refused = true) })
        assertTrue(lines.all { it is ChangeLine.Single })
    }

    @Test
    fun `an undoable change in the middle breaks the run`() {
        val changes = List(9) { change(it.toLong()) }
        val lines = group(changes) { it.id == 4L }
        assertEquals(listOf(4, 1, 4), lines.map { (it as? ChangeLine.Repeated)?.entries?.size ?: 1 })
        assertTrue(lines[1] is ChangeLine.Single)
    }
}
