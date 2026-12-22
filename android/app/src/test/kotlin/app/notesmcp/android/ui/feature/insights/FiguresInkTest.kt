package app.notesmcp.android.ui.feature.insights

import androidx.compose.ui.graphics.Color
import org.junit.Assert.assertEquals
import org.junit.Test

/** The Insights totals line inks the figures and leaves the words in the line's quieter colour. */
class FiguresInkTest {
    @Test
    fun `each figure is inked in order and the words are not`() {
        val line = figuresInk("5 total · 5 open · 0 done", listOf("5", "5", "0"), Color.Black)
        val inked = line.spanStyles.map { line.text.substring(it.start, it.end) to it.start }
        assertEquals(listOf("5" to 0, "5" to 10, "0" to 19), inked)
    }

    @Test
    fun `a figure missing from the text inks nothing after it`() {
        val line = figuresInk("total", listOf("7"), Color.Black)
        assertEquals(emptyList<Any>(), line.spanStyles)
    }
}
