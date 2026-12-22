package app.notesmcp.android.ui.designsystem

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * Every Cancel and Save pair sits on the right with Save last, in an ActionRow, so no dialog or form puts them on
 * the left. The record batch bar is a toolbar of actions, where Cancel ends the row, so it is not a pair.
 */
class CancelSitsRightTest {
    private val toolbars = setOf("RecordBatchBar.kt")

    /** How far above a Cancel button its ActionRow may open (a call with a comment and a long modifier). */
    private val lookback = 6

    @Test
    fun `every cancel button sits in an action row`() {
        val stray = File("src/main/kotlin").walk()
            .filter { it.extension == "kt" && it.name !in toolbars }
            .flatMap { file ->
                val lines = file.readLines()
                lines.indices
                    .filter { lines[it].contains("AppButton(stringResource(R.string.action_cancel)") }
                    .filterNot { at -> lines.subList(maxOf(0, at - lookback), at).any { it.inActionRow() } }
                    .map { "${file.name}:${it + 1}" }
            }
            .toList()
        assertEquals(emptyList<String>(), stray)
    }

    /** A dialog's actions slot is drawn in an ActionRow by AppDialog. */
    private fun String.inActionRow() = contains("ActionRow") || contains("actions = {")
}
