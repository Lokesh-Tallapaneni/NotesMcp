package app.notesmcp.android.domain.format

import org.junit.Assert.assertEquals
import org.junit.Test

/** `#123` in a body is an item ref the screen can open, as the server links it on the web. */
class ItemRefSpansTest {
    private fun refs(text: String) = Markdown.spans(text).mapNotNull { it.ref }

    @Test
    fun `a number on its own is an item ref`() {
        assertEquals(listOf("#12", "#7"), refs("Blocked by #12 and #7."))
    }

    @Test
    fun `numbers inside addresses, entities and words are not refs`() {
        assertEquals(emptyList<String>(), refs("see https://example.com/page#4, &#39; and a1#2"))
    }

    @Test
    fun `a ref inside code stays code`() {
        assertEquals(emptyList<String>(), refs("`#12`"))
    }

    @Test
    fun `a tag is not a ref`() {
        assertEquals(emptyList<String>(), refs("#urgent"))
    }

    @Test
    fun `the ref keeps its text`() {
        assertEquals("Blocked by #12.", Markdown.spans("Blocked by #12.").joinToString("") { it.text })
    }
}
