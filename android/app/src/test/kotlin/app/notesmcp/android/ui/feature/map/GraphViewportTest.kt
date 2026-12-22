package app.notesmcp.android.ui.feature.map

import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import org.junit.Assert.assertEquals
import org.junit.Test

/** The zoom and fit maths shared by the pinch and the buttons. */
class GraphViewportTest {
    private val delta = 0.001f

    @Test
    fun `it opens at full size`() {
        assertEquals(1f, GraphViewport().scale, delta)
        assertEquals(Offset.Zero, GraphViewport().pan)
    }

    @Test
    fun `zooming keeps the point at the centre where it is`() {
        val center = Offset(200f, 100f)
        val before = GraphViewport(scale = 1f, pan = Offset(-50f, 0f))
        val after = before.zoomed(ZOOM_STEP, center)
        val graphPoint = (center - before.pan) / before.scale
        assertEquals(center.x, graphPoint.x * after.scale + after.pan.x, delta)
        assertEquals(center.y, graphPoint.y * after.scale + after.pan.y, delta)
    }

    @Test
    fun `the visible part is the screen mapped back into the graph`() {
        val view = GraphViewport(scale = 2f, pan = Offset(-400f, -100f))
        val seen = view.visible(Size(1000f, 600f))
        assertEquals(200f, seen.left, delta)
        assertEquals(50f, seen.top, delta)
        assertEquals(500f, seen.width, delta)
        assertEquals(300f, seen.height, delta)
    }

    @Test
    fun `zoom stops at its limits`() {
        var view = GraphViewport()
        repeat(20) { view = view.zoomed(ZOOM_STEP, Offset.Zero) }
        assertEquals(MAX_ZOOM, view.scale, delta)
        repeat(40) { view = view.zoomed(1 / ZOOM_STEP, Offset.Zero) }
        assertEquals(MIN_ZOOM, view.scale, delta)
    }

    @Test
    fun `fit shows the whole graph, centred, never larger than full size`() {
        val wide = GraphViewport.fit(content = Size(2000f, 500f), screen = Size(1000f, 1000f))
        assertEquals(0.5f, wide.scale, delta)
        assertEquals(Offset(0f, 375f), wide.pan)
        val small = GraphViewport.fit(content = Size(200f, 100f), screen = Size(1000f, 1000f))
        assertEquals(1f, small.scale, delta)
        assertEquals(Offset(400f, 450f), small.pan)
    }
}
