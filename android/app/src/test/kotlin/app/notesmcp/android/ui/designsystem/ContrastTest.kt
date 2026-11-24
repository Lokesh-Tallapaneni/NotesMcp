package app.notesmcp.android.ui.designsystem

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.compositeOver
import app.notesmcp.android.ui.designsystem.tokens.AppColors
import app.notesmcp.android.ui.designsystem.tokens.DarkColors
import app.notesmcp.android.ui.designsystem.tokens.LightColors
import kotlin.math.pow
import org.junit.Assert.assertTrue
import org.junit.Test

/** Text must reach 4.5:1 against the surface it sits on, in both themes (WCAG AA, spec 11.7). */
class ContrastTest {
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

    private fun check(name: String, theme: String, fg: Color, bg: Color) {
        val value = ratio(fg, bg)
        assertTrue("$theme $name is %.2f:1, needs 4.5".format(value), value >= 4.5)
    }

    private fun checkTheme(theme: String, c: AppColors) {
        check("ink on bg", theme, c.ink, c.bg)
        check("ink on surface", theme, c.ink, c.surface)
        check("ink2 on bg", theme, c.ink2, c.bg)
        check("ink2 on surface", theme, c.ink2, c.surface)
        check("ink2 on sidebar", theme, c.ink2, c.sidebar)
        check("ink3 on bg", theme, c.ink3, c.bg)
        check("ink3 on surface", theme, c.ink3, c.surface)
        check("onInk on ink", theme, c.onInk, c.ink)
        check("signal on surface", theme, c.signal, c.surface)
        check("signal on bg", theme, c.signal, c.bg)
        check("wait on surface", theme, c.wait, c.surface)
        check("wait on waitSoft", theme, c.wait, c.waitSoft)
        check("agent on agentBg", theme, c.agent, c.agentBg)
        check("onInk on signal", theme, c.onInk, c.signal)
    }

    @Test
    fun `light theme text is readable`() = checkTheme("light", LightColors)

    @Test
    fun `dark theme text is readable`() = checkTheme("dark", DarkColors)
}
