package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.NoteSummary
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class MarkdownTablesTest {
    @Test
    fun `a pipe table under a separator becomes a table, rows padded and cut to the header`() {
        val body = "Before\n| Name | Owner |\n|---|:--:|\n| Ledger | Asha |\n| Refunds |\n| A | B | C |\nAfter"
        val blocks = Markdown.blocks(body)
        assertEquals(MarkdownBlock.Paragraph("Before"), blocks[0])
        assertEquals(
            MarkdownBlock.Table(
                listOf("Name", "Owner"),
                listOf(listOf("Ledger", "Asha"), listOf("Refunds", ""), listOf("A", "B"))
            ),
            blocks[1]
        )
        assertEquals(MarkdownBlock.Paragraph("After"), blocks[2])
    }

    @Test
    fun `pipe lines without a separator stay text`() {
        assertEquals(listOf(MarkdownBlock.Paragraph("| a | b | | c | d |")), Markdown.blocks("| a | b |\n| c | d |"))
    }

    @Test
    fun `footnote definitions are gathered at the end and references are marked`() {
        val blocks = Markdown.blocks("Fact[^1] here.\n\n[^1]: The source.\n\nMore.")
        assertEquals(MarkdownBlock.Footnotes(listOf(Footnote("1", "The source."))), blocks.last())
        assertEquals(MarkdownBlock.Paragraph("More."), blocks[1])
        val spans = Markdown.spans("Fact[^1] here.")
        assertEquals(MarkdownSpan("1", note = "1"), spans[1])
    }

    @Test
    fun `wiki links name a note and may show other text`() {
        assertEquals(MarkdownSpan("Release plan", wiki = "Release plan"), Markdown.spans("See [[Release plan]]")[1])
        assertEquals(MarkdownSpan("the plan", wiki = "Release plan"), Markdown.spans("[[Release plan|the plan]]")[0])
        assertEquals(MarkdownSpan("x", link = "https://a.b"), Markdown.spans("[x](https://a.b)")[0])
    }

    @Test
    fun `a wiki link may name a heading, and a hash inside a title stays in it`() {
        val heading = MarkdownSpan("Plan \u203a The scope", wiki = "Plan")
        assertEquals(heading, Markdown.spans("[[Plan#The scope]]")[0])
        assertEquals(MarkdownSpan("see", wiki = "Plan"), Markdown.spans("[[Plan#2. Scope|see]]")[0])
        listOf("C# notes", "Fix #12", "o/r#42 crash", "a#42").forEach {
            assertEquals(MarkdownSpan(it, wiki = it), Markdown.spans("[[$it]]")[0])
        }
    }

    @Test
    fun `a link opens the item the server found for its title, however it is spaced or cased`() {
        val linked = mapOf("old name" to "n9")
        assertEquals("n9", WikiLinks.linkedItem(" Old  Name", linked))
        assertNull(WikiLinks.linkedItem("Other", linked))
    }

    @Test
    fun `a wiki link resolves to the note of that plain title, exact case first`() {
        val notes = listOf(note("n1", "release plan"), note("n2", "**Release plan**"), note("n3", "Other"))
        assertEquals("n2", WikiLinks.resolve("Release plan", notes))
        assertEquals("n1", WikiLinks.resolve("RELEASE PLAN", notes))
        assertNull(WikiLinks.resolve("Missing", notes))
        assertNull(WikiLinks.resolve("  ", notes))
    }

    private fun note(id: String, title: String) = NoteSummary(
        id,
        title,
        "",
        "2026-11-26T00:00:00Z",
        "local",
        isTask = false,
        done = false,
        archived = false
    )

    @Test
    fun `a remote image is a link named by its alt text, never an image`() {
        assertEquals(
            listOf(MarkdownSpan("See "), MarkdownSpan("chart", link = "https://example.com/c.png")),
            Markdown.spans("See ![chart](https://example.com/c.png)")
        )
        assertEquals(
            MarkdownSpan("https://e.x/a.png", link = "https://e.x/a.png"),
            Markdown.spans("![](https://e.x/a.png)")[0]
        )
    }
}
