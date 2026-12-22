package app.notesmcp.android.ui.common

import app.notesmcp.android.domain.format.Markdown
import app.notesmcp.android.domain.format.MarkdownBlock
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Bodies come from the server and from agents: nothing in them may run, and only web links may be opened. */
class MarkdownSafetyTest {
    @Test
    fun `web mail and phone links are tappable`() {
        listOf("https://example.com", "http://example.com/a?b=c", "HTTPS://EXAMPLE.COM", "mailto:a@b.c", "tel:+1555")
            .forEach {
                assertTrue(it, isSafeLink(it))
            }
    }

    @Test
    fun `script data intent file and other schemes are never tappable`() {
        listOf(
            "javascript:alert(1)",
            "JavaScript:alert(1)",
            " javascript:alert(1)",
            "data:text/html;base64,PHNjcmlwdD4=",
            "intent://scan/#Intent;scheme=zxing;end",
            "file:///data/data/app/databases/app.db",
            "content://media/external",
            "vbscript:msgbox",
            "//example.com/no-scheme",
            "ftp://example.com"
        ).forEach { assertFalse(it, isSafeLink(it)) }
    }

    @Test
    fun `raw html is kept as plain text, never interpreted`() {
        listOf(
            "Before <script>alert('x')</script> after.",
            "<img src=\"x\" onerror=\"alert(1)\"> and text",
            "<iframe src=\"https://example.com\"></iframe> embedded",
            "<svg onload=\"alert(1)\"><script>alert(2)</script></svg>"
        ).forEach { body ->
            val block = Markdown.blocks(body).single() as MarkdownBlock.Paragraph
            assertEquals(body, block.text)
            assertEquals(body, Markdown.spans(block.text).joinToString("") { it.text })
        }
    }

    @Test
    fun `a script link keeps its target visible but carries no tappable link`() {
        val span = Markdown.spans("[click me](javascript:alert(1))").single { it.link != null }
        assertEquals("click me", span.text)
        assertFalse(isSafeLink(span.link.orEmpty()))
    }

    @Test
    fun `a very long body is read without failing`() {
        val body = (
            "## Heading\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n```\ncode\n```\n\n- [ ] task\n\n" +
                "x".repeat(2_000) + "\n\n"
            ).repeat(250)
        assertTrue(Markdown.blocks(body).size > 1_000)
    }

    @Test
    fun `a bare web address becomes a link without its trailing punctuation`() {
        val spans = Markdown.spans("See https://example.org/tickets/7. Then stop")
        assertEquals("https://example.org/tickets/7", spans.single { it.link != null }.link)
        assertEquals("See https://example.org/tickets/7. Then stop", spans.joinToString("") { it.text })
    }

    @Test
    fun `angle-bracket mail and phone links are links and lose their brackets`() {
        val spans = Markdown.spans("Mail <mailto:ops@example.com> or <tel:+15550100>")
        assertEquals(listOf("mailto:ops@example.com", "tel:+15550100"), spans.mapNotNull { it.link })
        assertEquals("Mail mailto:ops@example.com or tel:+15550100", spans.joinToString("") { it.text })
    }

    @Test
    fun `an address inside a markdown link is not linked twice`() {
        val spans = Markdown.spans("[runbook](https://example.com/r) and https://example.com/x")
        assertEquals(listOf("https://example.com/r", "https://example.com/x"), spans.mapNotNull { it.link })
    }

    @Test
    fun `a javascript address written bare is never linked`() {
        assertTrue(Markdown.spans("javascript:alert(1)").all { it.link == null })
    }

    @Test
    fun `only a plain web address opens an item's source page`() {
        listOf("https://github.com/o/r/issues/42", "HTTP://jira.example.com/browse/AB-1").forEach {
            assertTrue(it, isWebLink(it))
        }
        listOf("", "mailto:a@b.c", "javascript:alert(1)", " https://x.y", "https://x.y/a b", "intent://x").forEach {
            assertFalse(it, isWebLink(it))
        }
    }
}
