package app.notesmcp.android.ui.designsystem

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.compositeOver
import app.notesmcp.android.core.settings.Palette
import app.notesmcp.android.ui.designsystem.tokens.AppColors
import app.notesmcp.android.ui.designsystem.tokens.colorsFor
import kotlin.math.pow
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.junit.runners.Parameterized

/**
 * Every palette, light, dark and black: text reaches 4.5:1 on what it sits on (WCAG AA), and the hover and selected tints
 * stand at least 1.3:1 off every background, so a highlighted row is visible.
 */
@RunWith(Parameterized::class)
class ContrastTest(private val name: String, private val c: AppColors) {
    companion object {
        @JvmStatic
        @Parameterized.Parameters(name = "{0}")
        fun palettes(): List<Array<Any>> = Palette.entries.flatMap { palette ->
            listOf(false, true).map { dark ->
                arrayOf<Any>("${palette.wire} ${if (dark) "dark" else "light"}", colorsFor(palette, dark))
            } + listOf(arrayOf<Any>("${palette.wire} black", colorsFor(palette, dark = true, black = true)))
        }
    }

    private fun channel(value: Float): Double {
        val v = value.toDouble()
        return if (v <= 0.03928) v / 12.92 else ((v + 0.055) / 1.055).pow(2.4)
    }

    private fun luminance(color: Color): Double {
        val c = color.compositeOver(Color.White)
        return 0.2126 * channel(c.red) + 0.7152 * channel(c.green) + 0.0722 * channel(c.blue)
    }

    private fun ratio(a: Color, b: Color): Double {
        val (hi, lo) = listOf(luminance(a), luminance(b)).sortedDescending()
        return (hi + 0.05) / (lo + 0.05)
    }

    private fun check(pair: String, fg: Color, bg: Color, needs: Double) {
        val value = ratio(fg, bg)
        assertTrue("$name $pair is %.2f:1, needs %.1f".format(value, needs), value >= needs)
    }

    private fun text(pair: String, fg: Color, bg: Color) = check(pair, fg, bg, 4.5)

    @Test
    fun `text is readable on what it sits on`() {
        text("ink on bg", c.ink, c.bg)
        text("ink on surface", c.ink, c.surface)
        text("ink2 on bg", c.ink2, c.bg)
        text("ink2 on surface", c.ink2, c.surface)
        text("ink2 on sidebar", c.ink2, c.sidebar)
        text("onInk on ink", c.onInk, c.ink)
        text("signal on surface", c.signal, c.surface)
        text("signal on bg", c.signal, c.bg)
        text("wait on surface", c.wait, c.surface)
        text("wait on waitSoft", c.wait, c.waitSoft)
        text("positive on surface", c.positive, c.surface)
        text("agent on agentBg", c.agent, c.agentBg)
        text("onInk on signal", c.onInk, c.signal)
    }

    @Test
    fun `the faintest text is readable on every background and on a selected row`() {
        text("ink3 on bg", c.ink3, c.bg)
        text("ink3 on surface", c.ink3, c.surface)
        text("ink3 on selected", c.ink3, c.selected)
    }

    @Test
    fun `the accent reads as text and carries text`() {
        text("accent on surface", c.accent, c.surface)
        text("accent on accentSoft", c.accent, c.accentSoft)
        text("onAccent on accent", c.onAccent, c.accent)
        text("onAccent on accentHover", c.onAccent, c.accentHover)
    }

    @Test
    fun `hover and selected tints stand off every background`() {
        for ((tint, color) in listOf("selected" to c.selected, "hover" to c.hover)) {
            check("$tint on bg", color, c.bg, 1.3)
            check("$tint on surface", color, c.surface, 1.3)
            check("$tint on sidebar", color, c.sidebar, 1.3)
        }
    }
}
