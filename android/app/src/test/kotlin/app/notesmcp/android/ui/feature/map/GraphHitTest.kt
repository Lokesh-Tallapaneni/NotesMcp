package app.notesmcp.android.ui.feature.map

import androidx.compose.ui.geometry.Offset
import app.notesmcp.android.domain.model.Graph
import app.notesmcp.android.domain.model.GraphNode
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.task.GraphLayouts
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class GraphHitTest {
    private fun node(id: String) = GraphNode(id, "Task $id", TaskStatus.OPEN, null, null, 0, 0, "local")

    private val layout = GraphLayouts.layered(Graph(listOf(node("a"), node("b")), listOf("a" to "b")))

    @Test
    fun aTouchInsideABoxFindsItsTask() {
        assertEquals("a", layout.nodeAt(Offset(30f, 30f))?.node?.id)
        // The second column starts after the first box and the gap between them.
        assertEquals("b", layout.nodeAt(Offset(16f + 168f + 64f + 10f, 30f))?.node?.id)
    }

    @Test
    fun aTouchOnTheMarginOrTheGapFindsNothing() {
        assertNull(layout.nodeAt(Offset(4f, 4f)))
        assertNull(layout.nodeAt(Offset(16f + 168f + 20f, 30f)))
    }

    @Test
    fun boxesScaleWithTheScreenDensityAndTheTextHeight() {
        val phone = GraphGeometry(unit = 2.75f, nodeHeight = 100f)
        val box = phone.bounds(layout.placements.first { it.node.id == "a" })
        assertEquals(168f * 2.75f, box.width, 0.01f)
        assertEquals(100f, box.height, 0.01f)
        assertEquals("a", layout.nodeAt(Offset(box.left + 5f, box.top + 5f), phone)?.node?.id)
        // The geometry, not a constant, decides what is a box: this pixel is a gap at 1x.
        assertNull(layout.nodeAt(Offset(box.right - 5f, box.bottom - 5f), GraphGeometry(1f)))
    }

    @Test
    fun theContentWidthCoversEveryColumnAndGap() {
        assertEquals(2 * 16f + 2 * 168f + 64f, GraphGeometry(1f).contentWidth(layout), 0.01f)
    }
}
