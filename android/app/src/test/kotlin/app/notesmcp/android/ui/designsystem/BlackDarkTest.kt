package app.notesmcp.android.ui.designsystem

import androidx.compose.ui.graphics.Color
import app.notesmcp.android.core.settings.Palette
import app.notesmcp.android.ui.designsystem.tokens.colorsFor
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Test

class BlackDarkTest {
    @Test
    fun `black turns a dark palette's page near-black and keeps its panels lifted`() {
        for (palette in Palette.entries) {
            val dark = colorsFor(palette, dark = true)
            val black = colorsFor(palette, dark = true, black = true)
            assertEquals(NEAR_BLACK, black.bg)
            assertEquals(NEAR_BLACK, black.sidebar)
            assertEquals(dark.bg, black.surface)
            assertEquals(dark.accent, black.accent)
            assertNotEquals(dark, black)
        }
    }

    @Test
    fun `black changes nothing in light mode`() {
        for (palette in Palette.entries) {
            assertEquals(colorsFor(palette, dark = false), colorsFor(palette, dark = false, black = true))
        }
    }

    private companion object {
        val NEAR_BLACK = Color(0xFF050505)
    }
}
