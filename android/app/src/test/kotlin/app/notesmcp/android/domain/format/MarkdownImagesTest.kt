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
    fun `a picture inside a sentence is drawn as a picture between its text, as on the web`() {
        assertEquals(
            listOf(
                MarkdownBlock.Paragraph("Embedded:"),
                MarkdownBlock.Image("red", "attachment:01ABCDEFGHJKMNPQRSTVWXYZ12"),
                MarkdownBlock.Paragraph("and more")
            ),
            Markdown.blocks("Embedded: ![red](attachment:01ABCDEFGHJKMNPQRSTVWXYZ12) and more")
        )
    }

    @Test
    fun `a picture in a list item, task or quote is drawn after the line's text, as the web shows it`() {
        val red = MarkdownBlock.Image("red", "attachment:01ABCDEFGHJKMNPQRSTVWXYZ12")
        assertEquals(
            listOf(MarkdownBlock.Bullet("Chart:", 0), red),
            Markdown.blocks("- Chart: ![red](attachment:01ABCDEFGHJKMNPQRSTVWXYZ12)")
        )
        assertEquals(
            listOf(MarkdownBlock.Task("Check this", false, 0, 0), red),
            Markdown.blocks("- [ ] Check ![red](attachment:01ABCDEFGHJKMNPQRSTVWXYZ12) this")
        )
        assertEquals(
            listOf(MarkdownBlock.Quote("Seen"), red),
            Markdown.blocks("> Seen ![red](attachment:01ABCDEFGHJKMNPQRSTVWXYZ12)")
        )
    }

    @Test
    fun `a picture inside a link stays a link`() {
        val blocks = Markdown.blocks("See [![x](https://example.com/a.png)](https://example.com) here")
        assertEquals(1, blocks.size)
        assertEquals(true, blocks[0] is MarkdownBlock.Paragraph)
    }
}
