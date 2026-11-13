package app.notesmcp.android

import org.junit.Assert.assertEquals
import org.junit.Test

class PaletteTest {
    @Test
    fun lightThemeUsesPaperBackground() {
        assertEquals(0xFFF4F3EF, paletteFor(isDark = false).background)
    }

    @Test
    fun darkThemeUsesDarkBackground() {
        assertEquals(0xFF141311, paletteFor(isDark = true).background)
    }
}
