package app.notesmcp.android.ui.feature.attachment

import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.unit.IntSize
import org.junit.Assert.assertEquals
import org.junit.Test

/** A zoomed picture pans only as far as its own edges, so it can never be dragged off the screen. */
class KeepInPaneTest {
    private val pane = IntSize(400, 800)

    @Test
    fun `at fit size the picture does not move`() {
        assertEquals(Offset.Zero, keepInPane(Offset(300f, -500f), pane, 1f))
    }

    @Test
    fun `zoomed in it moves up to its edges and no further`() {
        assertEquals(Offset(200f, -400f), keepInPane(Offset(900f, -900f), pane, 2f))
        assertEquals(Offset(50f, 60f), keepInPane(Offset(50f, 60f), pane, 2f))
    }
}
