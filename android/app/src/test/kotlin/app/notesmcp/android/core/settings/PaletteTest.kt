package app.notesmcp.android.core.settings

import org.junit.Assert.assertEquals
import org.junit.Test

class PaletteTest {
    @Test
    fun `every palette reads back from the name the server stores`() {
        Palette.entries.forEach { assertEquals(it, Palette.parse(it.wire)) }
        assertEquals(listOf("graphite", "paper", "console"), Palette.entries.map { it.wire })
    }

    @Test
    fun `nothing saved or a name this app does not know draws in Graphite`() {
        assertEquals(Palette.GRAPHITE, Palette.parse(null))
        assertEquals(Palette.GRAPHITE, Palette.parse("neon"))
        assertEquals(Palette.GRAPHITE, Palette.parse("Paper"))
    }
}
