package app.notesmcp.android.ui.designsystem.components

import org.junit.Assert.assertEquals
import org.junit.Test

class ScrollEdgesTest {
    @Test
    fun `a strip that fits has no edge to hint at`() {
        assertEquals(ScrollEdges(start = false, end = false), scrollEdges(value = 0, max = 0))
    }

    @Test
    fun `at the start only the end hides content`() {
        assertEquals(ScrollEdges(start = false, end = true), scrollEdges(value = 0, max = 120))
    }

    @Test
    fun `in the middle both ends hide content`() {
        assertEquals(ScrollEdges(start = true, end = true), scrollEdges(value = 40, max = 120))
    }

    @Test
    fun `at the end only the start hides content`() {
        assertEquals(ScrollEdges(start = true, end = false), scrollEdges(value = 120, max = 120))
    }
}
