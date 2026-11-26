package app.notesmcp.android.domain.format

import org.junit.Assert.assertEquals
import org.junit.Test

class MarkdownImagesTest {
    @Test
    fun `a picture alone on a line is an image block`() {
        val blocks = Markdown.blocks("Before\n![Diagram](https://example.com/a.png)\nAfter")
        assertEquals(MarkdownBlock.Paragraph("Before"), blocks[0])
        assertEquals(MarkdownBlock.Image("Diagram", "https://example.com/a.png"), blocks[1])
        assertEquals(MarkdownBlock.Paragraph("After"), blocks[2])
    }

    @Test
    fun `an attachment picture keeps its reference`() {
        assertEquals(
            listOf(MarkdownBlock.Image("", "attachment:01ABCDEFGHJKMNPQRSTVWXYZ12")),
            Markdown.blocks("![](attachment:01ABCDEFGHJKMNPQRSTVWXYZ12)")
        )
    }

    @Test
    fun `a picture inside a sentence stays a link in the text`() {
        val blocks = Markdown.blocks("See ![x](https://example.com/a.png) here")
        assertEquals(1, blocks.size)
        assertEquals(true, blocks[0] is MarkdownBlock.Paragraph)
    }
}
