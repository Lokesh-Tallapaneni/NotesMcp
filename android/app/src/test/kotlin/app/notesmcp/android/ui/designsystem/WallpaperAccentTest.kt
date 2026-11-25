package app.notesmcp.android.ui.designsystem

import androidx.compose.ui.graphics.Color
import app.notesmcp.android.ui.designsystem.tokens.DarkColors
import app.notesmcp.android.ui.designsystem.tokens.LightColors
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
    fun `a readable accent replaces only the decorative colours`() {
        val accent = Color(0xFF1B5E20)
        val themed = LightColors.withWallpaperAccent(accent)
        assertEquals(accent, themed.agent)
        assertTrue(themed.agentBg != LightColors.agentBg && themed.selected != LightColors.selected)
        assertEquals(LightColors.signal, themed.signal)
        assertEquals(LightColors.wait, themed.wait)
        assertEquals(LightColors.positive, themed.positive)
        assertEquals(LightColors.ink, themed.ink)
    }

    @Test
    fun `an accent that is hard to read is ignored in both themes`() {
        assertEquals(LightColors, LightColors.withWallpaperAccent(Color(0xFFFFEB3B)))
        assertEquals(DarkColors, DarkColors.withWallpaperAccent(Color(0xFF202020)))
        assertTrue(contrastRatio(Color(0xFFFFEB3B), LightColors.surface) < MIN_ACCENT_CONTRAST)
    }
}
