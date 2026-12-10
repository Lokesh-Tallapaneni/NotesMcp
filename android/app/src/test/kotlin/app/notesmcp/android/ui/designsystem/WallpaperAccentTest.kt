package app.notesmcp.android.ui.designsystem

import androidx.compose.ui.graphics.Color
import app.notesmcp.android.ui.designsystem.tokens.ConsoleDark
import app.notesmcp.android.ui.designsystem.tokens.GraphiteLight
import app.notesmcp.android.ui.designsystem.tokens.MIN_ACCENT_CONTRAST
import app.notesmcp.android.ui.designsystem.tokens.contrastRatio
import app.notesmcp.android.ui.designsystem.tokens.withWallpaperAccent
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class WallpaperAccentTest {
    @Test
    fun `contrast of black on white is 21 and of a colour with itself is 1`() {
        assertEquals(21f, contrastRatio(Color.Black, Color.White), 0.05f)
        assertEquals(1f, contrastRatio(Color.Red, Color.Red), 0.001f)
    }

    @Test
    fun `a readable accent replaces the palette's accent and agent colour only`() {
        val accent = Color(0xFF1B5E20)
        val themed = GraphiteLight.withWallpaperAccent(accent)
        assertEquals(accent, themed.accent)
        assertEquals(accent, themed.agent)
        assertEquals(GraphiteLight.surface, themed.onAccent)
        assertTrue(themed.accentSoft != GraphiteLight.accentSoft && themed.agentBg != GraphiteLight.agentBg)
        // The row tints stay the palette's, which are checked to stand 1.3:1 off every background.
        assertEquals(GraphiteLight.selected, themed.selected)
        assertEquals(GraphiteLight.hover, themed.hover)
        assertEquals(GraphiteLight.signal, themed.signal)
        assertEquals(GraphiteLight.wait, themed.wait)
        assertEquals(GraphiteLight.positive, themed.positive)
        assertEquals(GraphiteLight.ink, themed.ink)
    }

    @Test
    fun `an accent that is hard to read is ignored in both themes`() {
        assertEquals(GraphiteLight, GraphiteLight.withWallpaperAccent(Color(0xFFFFEB3B)))
        assertEquals(ConsoleDark, ConsoleDark.withWallpaperAccent(Color(0xFF202020)))
        assertTrue(contrastRatio(Color(0xFFFFEB3B), GraphiteLight.surface) < MIN_ACCENT_CONTRAST)
    }
}
