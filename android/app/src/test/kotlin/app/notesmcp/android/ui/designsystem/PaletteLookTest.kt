package app.notesmcp.android.ui.designsystem

import androidx.compose.ui.unit.dp
import app.notesmcp.android.core.settings.Palette
import app.notesmcp.android.ui.designsystem.tokens.AppTypography
import app.notesmcp.android.ui.designsystem.tokens.Faces
import app.notesmcp.android.ui.designsystem.tokens.FrauncesFamily
import app.notesmcp.android.ui.designsystem.tokens.InterFamily
import app.notesmcp.android.ui.designsystem.tokens.InterTightFamily
import app.notesmcp.android.ui.designsystem.tokens.MonoFamily
import app.notesmcp.android.ui.designsystem.tokens.PlexMonoFamily
import app.notesmcp.android.ui.designsystem.tokens.RadiusSet
import app.notesmcp.android.ui.designsystem.tokens.colorsFor
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Test

/** Each palette's faces and corners are the web's (ds.css `--font-*` and `--r-*`). */
class PaletteLookTest {
    @Test
    fun `Console sets titles in Fraunces, labels and figures in Plex Mono and the rest in Inter Tight`() {
        val type = AppTypography(Faces.forPalette(Palette.CONSOLE))
        assertEquals(FrauncesFamily, type.pageTitleCompact.fontFamily)
        assertEquals(FrauncesFamily, type.heading.fontFamily)
        assertEquals(PlexMonoFamily, type.caption.fontFamily)
        assertEquals(PlexMonoFamily, type.stat.fontFamily)
        assertEquals(InterTightFamily, type.body.fontFamily)
        assertEquals(InterTightFamily, type.button.fontFamily)
        assertEquals(MonoFamily, type.codeBlock.fontFamily)
    }

    @Test
    fun `Graphite and Paper set everything but code in Inter`() {
        for (palette in listOf(Palette.GRAPHITE, Palette.PAPER)) {
            val type = AppTypography(Faces.forPalette(palette))
            listOf(type.pageTitle, type.heading, type.body, type.caption, type.stat).forEach {
                assertEquals(InterFamily, it.fontFamily)
            }
            assertEquals(MonoFamily, type.codeInline.fontFamily)
        }
    }

    @Test
    fun `corners follow the palette`() {
        assertEquals(RadiusSet(4.dp, 8.dp, 12.dp, 16.dp), RadiusSet.forPalette(Palette.GRAPHITE))
        assertEquals(RadiusSet(4.dp, 6.dp, 10.dp, 16.dp), RadiusSet.forPalette(Palette.PAPER))
        assertEquals(RadiusSet(2.dp, 3.dp, 4.dp, 6.dp), RadiusSet.forPalette(Palette.CONSOLE))
    }

    @Test
    fun `each palette and mode is its own set of colours`() {
        val all = Palette.entries.flatMap { p -> listOf(colorsFor(p, false), colorsFor(p, true)) }
        assertEquals(all.size, all.toSet().size)
        Palette.entries.forEach {
            assertEquals(false, colorsFor(it, false).isDark)
            assertEquals(true, colorsFor(it, true).isDark)
            assertNotEquals(colorsFor(it, false).accent, colorsFor(it, true).accent)
        }
    }
}
