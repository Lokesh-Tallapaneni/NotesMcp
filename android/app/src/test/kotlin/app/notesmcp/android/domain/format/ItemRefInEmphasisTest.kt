package app.notesmcp.android.domain.format

import org.junit.Assert.assertEquals
import org.junit.Test

/** `**#12**`, `*#12*` and `_#12_` still open item 12, and keep their emphasis. */
class ItemRefInEmphasisTest {
    @Test
    fun `a bold ref is a bold item ref`() {
        assertEquals(listOf(MarkdownSpan("#12", bold = true, ref = "#12")), Markdown.spans("**#12**"))
    }

    @Test
    fun `a starred ref is an italic item ref`() {
        assertEquals(listOf(MarkdownSpan("#12", italic = true, ref = "#12")), Markdown.spans("*#12*"))
    }

    @Test
    fun `an underscored ref is an italic item ref`() {
        assertEquals(listOf(MarkdownSpan("#12", italic = true, ref = "#12")), Markdown.spans("_#12_"))
    }

    @Test
    fun `the words around a ref in emphasis keep the emphasis`() {
        assertEquals(
            listOf(
                MarkdownSpan("Blocked by ", bold = true),
                MarkdownSpan("#12", bold = true, ref = "#12"),
                MarkdownSpan(" now", bold = true)
            ),
            Markdown.spans("**Blocked by #12 now**")
        )
    }

    @Test
    fun `a number inside a word in emphasis is not a ref`() {
        assertEquals(listOf(MarkdownSpan("a1#2", bold = true)), Markdown.spans("**a1#2**"))
    }
}
