package app.notesmcp.android.domain.format

import org.junit.Assert.assertEquals
import org.junit.Test

class MarkdownFencesTest {
    @Test
    fun `a shorter or different fence inside a code block stays code`() {
        val body = "````md\n```\n~~~\n```` x\n````\nAfter"
        assertEquals(
            listOf(MarkdownBlock.Code("```\n~~~\n```` x"), MarkdownBlock.Paragraph("After")),
            Markdown.blocks(body)
        )
    }

    @Test
    fun `a longer fence of the same character closes the block`() {
        assertEquals(
            listOf(MarkdownBlock.Code("x"), MarkdownBlock.Paragraph("After")),
            Markdown.blocks("~~~\nx\n~~~~~\nAfter")
        )
    }
}
