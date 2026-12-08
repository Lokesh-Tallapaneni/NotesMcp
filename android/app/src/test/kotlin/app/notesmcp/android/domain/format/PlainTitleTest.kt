package app.notesmcp.android.domain.format

import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.junit.runners.Parameterized

@RunWith(Parameterized::class)
class PlainTitleTest(private val raw: String, private val plain: String) {
    @Test
    fun `a title reads as plain text`() {
        assertEquals(plain, Markdown.plainTitle(raw))
    }

    companion object {
        @JvmStatic
        @Parameterized.Parameters(name = "{0}")
        fun cases() = listOf(
            arrayOf("Todoist on mobile ([Watch](https://youtu.be/3VVTwfjs))", "Todoist on mobile (Watch)"),
            arrayOf("See ![logo](http://x/l.png) here", "See logo here"),
            arrayOf("**Bold** and `code` and ~~gone~~", "Bold and code and gone"),
            // Brackets and leading markers are part of a title, as on the web.
            arrayOf("[E2E-B] offset repro", "[E2E-B] offset repro"),
            arrayOf("[ ] Buy milk", "[ ] Buy milk"),
            arrayOf("## Plan", "## Plan"),
            arrayOf("- Item", "- Item"),
            arrayOf("See [[Roadmap|the plan]] and [[Ops]]", "See the plan and Ops"),
            arrayOf("Spaces   and\ttabs", "Spaces and tabs"),
            arrayOf("snake_case stays", "snake_case stays"),
            arrayOf("Plain title", "Plain title"),
            arrayOf("", "")
        )
    }
}
