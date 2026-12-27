package app.notesmcp.android.ui

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Text the person reads lives in strings.xml and names the places the web app really has (design A11). */
class StringsTest {
    private val main = File("src/main")
    private val strings = File(main, "res/values/strings.xml").readText()

    @Test
    fun `help text names the API keys tab of the web app`() {
        assertFalse("Settings › Keys is not a place in the web app", strings.contains("Settings › Keys"))
        assertEquals(6, Regex("Settings › API keys").findAll(strings).count())
    }

    @Test
    fun `a place in Settings is written one way`() {
        assertFalse("write Settings › Tab", Regex("Settings(,| →| ->| >) ").containsMatchIn(strings))
        assertEquals(3, Regex("Settings › Phone › Connect a phone").findAll(strings).count())
        val afterSignOut = "Settings › Phone, or in Settings › API keys if you pasted the key."
        assertEquals(4, Regex.fromLiteral(afterSignOut).findAll(strings).count())
    }

    @Test
    fun `the Undo label comes from strings and not from a literal`() {
        assertTrue(strings.contains("<string name=\"action_undo\">Undo</string>"))
        val literal = Regex("""AppText\("Undo\"""")
        val offenders = File(main, "kotlin").walkTopDown().filter { it.extension == "kt" }
            .filter { literal.containsMatchIn(it.readText()) }.map { it.name }.toList()
        assertEquals(emptyList<String>(), offenders)
    }

    @Test
    fun `the design system says nothing in English of its own`() {
        // A label default or a status name written in Kotlin stays English in every locale and in TalkBack.
        val english = Regex("""(?:: String\??\s*=\s*|\()"[A-Z][a-z]+(?: [a-z]+)*"\)?[,)]""")
        val comment = Regex("""^\s*(?:\*|/\*|//)""")
        val offenders = File(main, "kotlin/app/notesmcp/android/ui/designsystem").walkTopDown()
            .filter { it.extension == "kt" }
            .flatMap { file -> file.readLines().filterNot(comment::containsMatchIn).map { file.name to it } }
            .filter { (_, line) -> english.containsMatchIn(line) }
            .map { (name, line) -> "$name: ${line.trim()}" }
            .toList()
        assertEquals(emptyList<String>(), offenders)
    }

    @Test
    fun `toasts and empty-state titles end without a full stop`() {
        // A title, label, button, toast or chip ends without one; hints, notes and banners keep theirs.
        val short = Regex("(?:notice_done|toast)_[a-z_]+|notice_queued|notice_sync_running|[a-z_]+_empty")

        // Field errors and the widget's two-sentence line are sentences, not titles.
        fun isSentence(name: String) = name.startsWith("connect_error_") || name == "widget_empty"
        val offenders = Regex("<string name=\"([a-z_]+)\">([^<]*)</string>").findAll(strings)
            .filter { short.matches(it.groupValues[1]) && !isSentence(it.groupValues[1]) }
            .filter { it.groupValues[2].endsWith(".") }
            .map { it.groupValues[1] }.toList()
        assertEquals(emptyList<String>(), offenders)
    }
}
