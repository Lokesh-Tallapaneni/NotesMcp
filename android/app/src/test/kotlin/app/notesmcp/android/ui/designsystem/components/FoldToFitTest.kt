package app.notesmcp.android.ui.designsystem.components

import org.junit.Assert.assertEquals
import org.junit.Test

/** A project path too long for its line folds its middle, so the project's own name (the leaf) stays. */
class FoldToFitTest {
    private val path = "Data › Data Search › Search reliability Q2 › Milestone 9"

    private fun fitsIn(chars: Int): (String) -> Boolean = { it.length <= chars }

    @Test
    fun `a path that fits is shown whole`() {
        assertEquals(path, foldToFit(path, " › ", fitsIn(100)))
    }

    @Test
    fun `a long path keeps its root and as many last parts as fit`() {
        assertEquals("Data › … › Search reliability Q2 › Milestone 9", foldToFit(path, " › ", fitsIn(48)))
        assertEquals("Data › … › Milestone 9", foldToFit(path, " › ", fitsIn(30)))
    }

    @Test
    fun `when nothing fits the root and the leaf are what is left for the line's ellipsis`() {
        assertEquals("Data › … › Milestone 9", foldToFit(path, " › ", fitsIn(5)))
    }

    @Test
    fun `two parts are never folded`() {
        assertEquals("Data › Data Search", foldToFit("Data › Data Search", " › ", fitsIn(5)))
    }
}
