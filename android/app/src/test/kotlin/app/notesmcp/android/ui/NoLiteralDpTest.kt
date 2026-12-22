package app.notesmcp.android.ui

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Test

/** Sizes come from the design system's tokens; a screen never names its own dp (MOB-024). Zero is not a size. */
class NoLiteralDpTest {
    private val main = File("src/main/kotlin/app/notesmcp/android")
    private val designSystem = File(main, "ui/designsystem")
    private val literal = Regex("""(?<![\w.])(?:[1-9]\d*(?:\.\d+)?|0\.\d*[1-9]\d*)\.dp\b""")

    @Test
    fun `no dp literal outside the design system`() {
        val found = main.walkTopDown()
            .filter { it.extension == "kt" && !it.startsWith(designSystem) }
            .flatMap { file ->
                file.readLines().withIndex()
                    .filter { (_, line) -> !line.trimStart().startsWith("*") && !line.trimStart().startsWith("//") }
                    .filter { (_, line) -> literal.containsMatchIn(line) }
                    .map { (i, line) -> "${file.name}:${i + 1}: ${line.trim()}" }
            }.toList()
        assertEquals(emptyList<String>(), found)
    }
}
