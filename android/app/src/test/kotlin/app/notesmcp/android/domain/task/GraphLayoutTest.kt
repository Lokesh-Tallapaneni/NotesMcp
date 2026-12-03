package app.notesmcp.android.domain.task

import app.notesmcp.android.domain.model.Graph
import app.notesmcp.android.domain.model.GraphNode
import app.notesmcp.android.domain.model.TaskStatus
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class GraphLayoutTest {
    private fun node(id: String) = GraphNode(id, "Task $id", TaskStatus.OPEN, null, null, 0, 0, "local")

    private fun layout(vararg ids: String, blocks: List<Pair<String, String>>) =
        GraphLayouts.layered(Graph(ids.map(::node), blocks))

    private fun GraphLayout.column(id: String) = placements.first { it.node.id == id }.column

    private fun GraphLayout.row(id: String) = placements.first { it.node.id == id }.row

    @Test
    fun aTaskSitsOneColumnRightOfItsFurthestBlocker() {
        val l = layout("a", "b", "c", blocks = listOf("a" to "b", "b" to "c", "a" to "c"))
        assertEquals(listOf(0, 1, 2), listOf("a", "b", "c").map { l.column(it) })
        assertEquals(3, l.columns)
    }

    @Test
    fun tasksWithNoDependencyAreLeftOut() {
        val l = layout("a", "b", "lonely", blocks = listOf("a" to "b"))
        assertEquals(setOf("a", "b"), l.placements.map { it.node.id }.toSet())
    }

    @Test
    fun edgesNamingAMissingTaskOrTheTaskItselfAreDropped() {
        val l = layout("a", "b", blocks = listOf("a" to "b", "a" to "ghost", "b" to "b", "a" to "b"))
        assertEquals(listOf("a" to "b"), l.edges)
    }

    @Test
    fun aCycleDoesNotLoopAndEveryTaskIsStillPlaced() {
        val l = layout("a", "b", "c", blocks = listOf("a" to "b", "b" to "c", "c" to "b"))
        assertEquals(setOf("a", "b", "c"), l.placements.map { it.node.id }.toSet())
        assertTrue(l.column("a") == 0)
        assertTrue(l.column("b") > l.column("a") && l.column("c") > l.column("a"))
    }

    @Test
    fun rowsInAColumnAreDistinctAndFollowTheirBlockers() {
        val l = layout("a1", "a2", "b1", "b2", blocks = listOf("a1" to "b2", "a2" to "b1"))
        assertEquals(listOf(0, 1), listOf("a1", "a2").map { l.row(it) })
        // b2 hangs under a1 (row 0), b1 under a2 (row 1): placed in that order, so the two edges do not cross.
        assertEquals(listOf(1, 0), listOf("b1", "b2").map { l.row(it) })
        assertEquals(2, l.rows)
    }

    @Test
    fun anEmptyGraphHasNoColumns() {
        val l = GraphLayouts.layered(Graph(emptyList(), emptyList()))
        assertEquals(0, l.columns)
        assertEquals(0, l.rows)
    }
}
