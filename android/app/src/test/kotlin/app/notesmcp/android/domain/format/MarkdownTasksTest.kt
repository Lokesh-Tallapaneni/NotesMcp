package app.notesmcp.android.domain.format

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class MarkdownTasksTest {
    private fun tasks(body: String) = Markdown.blocks(body).filterIsInstance<MarkdownBlock.Task>()

    @Test
    fun `plain and nested tasks are found with their source lines`() {
        val found = tasks("- [ ] a\n  - [x] b\n- [ ] c")
        assertEquals(listOf(0, 1, 2), found.map { it.line })
        assertEquals(listOf(false, true, false), found.map { it.checked })
    }

    @Test
    fun `a checkbox inside a backtick fence is code, not a task`() {
        assertTrue(tasks("```\n- [ ] in a fence\n```").isEmpty())
    }

    @Test
    fun `a checkbox inside a tilde fence is code, not a task`() {
        val blocks = Markdown.blocks("~~~\n- [ ] in a tilde fence\n~~~")
        assertTrue(blocks.filterIsInstance<MarkdownBlock.Task>().isEmpty())
        assertEquals(1, blocks.filterIsInstance<MarkdownBlock.Code>().size)
    }

    @Test
    fun `a checkbox in indented code after a paragraph break is code, not a task`() {
        assertTrue(tasks("text\n\n    - [ ] indented code").isEmpty())
        assertTrue(tasks("    - [ ] first line indented").isEmpty())
        assertTrue(tasks("text\n\n\t- [ ] tab indented").isEmpty())
    }

    @Test
    fun `a deeply nested task under a list item is still a task`() {
        assertEquals(listOf(0, 2), tasks("- [ ] a\n\n    - [ ] nested after a blank line").map { it.line })
    }

    @Test
    fun `tasks after a code fence still get their own line numbers`() {
        val found = tasks("```\nx\n```\n- [ ] after")
        assertEquals(listOf(3), found.map { it.line })
    }
}
