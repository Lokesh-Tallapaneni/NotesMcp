package app.notesmcp.android.ui.feature.lists

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.font.FontWeight
import org.junit.Assert.assertEquals
import org.junit.Test

/** A chat search result uses two weights at most: a medium author and a tinted match, never bold. */
class ChatSearchHighlightTest {
    private val match = SpanStyle(background = Color.Yellow, color = Color.Black)

    @Test
    fun `the author is medium and each match is tinted`() {
        val line = highlighted("Planner: ", "moved the budget review", "budget", match)
        val styles = line.spanStyles.map { Triple(line.text.substring(it.start, it.end), it.item.fontWeight, it.item) }
        assertEquals("Planner: " to FontWeight.Medium, styles[0].first to styles[0].second)
        assertEquals("budget", styles[1].first)
        assertEquals(match, styles[1].third)
    }

    @Test
    fun `no part of a result is bold`() {
        val line = highlighted("Planner: ", "budget budget", "budget", match)
        val heavy = line.spanStyles.mapNotNull { it.item.fontWeight }.filter { it > FontWeight.Medium }
        assertEquals(emptyList<FontWeight>(), heavy)
    }
}
