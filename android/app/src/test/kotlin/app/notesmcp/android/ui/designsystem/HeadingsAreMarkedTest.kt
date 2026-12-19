package app.notesmcp.android.ui.designsystem

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Test

/** Page titles and section headings are marked as headings, so TalkBack can jump through a screen by heading. */
class HeadingsAreMarkedTest {
    private val sources = File("src/main/kotlin").walk().filter { it.extension == "kt" }.toList()

    /** The app's name above the sidebar and an empty state's message use title styles but are not headings. */
    private val notHeadings = setOf("NavBars.kt", "Feedback.kt")

    @Test
    fun `every page title is a heading`() {
        val unmarked = sources.filter { it.name !in notHeadings }.flatMap { file ->
            appTextCalls(file.readText())
                .filter { "type.pageTitle" in it || "type.sectionTitle" in it }
                .filterNot { "asHeading()" in it }
                .map { "${file.name}: ${it.take(80)}" }
        }
        assertEquals(emptyList<String>(), unmarked)
    }

    @Test
    fun `section headers mark their title`() {
        // Every screen's section header is the shared one; Today's private copy is gone (MOB-008).
        val headers = listOf("fun SectionHeader(")
        val unmarked = headers.filter { header ->
            val file = sources.first { header in it.readText() }.readText()
            "asHeading()" !in file.substring(file.indexOf(header)).substringBefore("\n}\n")
        }
        assertEquals(emptyList<String>(), unmarked)
    }

    /** The text of each `AppText(...)` call, up to its closing parenthesis. */
    private fun appTextCalls(text: String): List<String> {
        val calls = mutableListOf<String>()
        var at = text.indexOf("AppText(")
        while (at >= 0) {
            var depth = 0
            var end = at + "AppText".length
            do {
                when (text[end]) {
                    '(' -> depth++
                    ')' -> depth--
                }
                end++
            } while (depth > 0 && end < text.length)
            calls += text.substring(at, end)
            at = text.indexOf("AppText(", end)
        }
        return calls
    }
}
