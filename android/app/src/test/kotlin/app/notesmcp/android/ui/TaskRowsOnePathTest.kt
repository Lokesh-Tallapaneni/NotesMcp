package app.notesmcp.android.ui

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Test

/** A task looks the same on every list because every task list draws it with FlatListRow (MOB-018). */
class TaskRowsOnePathTest {
    private val ui = File("src/main/kotlin/app/notesmcp/android/ui")

    @Test
    fun `no list draws a task with the composed ListRow`() {
        val composedTask = Regex("""(?<![A-Za-z])ListRow\(\s*\w+\.toRowContent\(""")
        val offenders = ui.walkTopDown().filter { it.extension == "kt" }
            .filter { composedTask.containsMatchIn(it.readText()) }.map { it.name }.toList()
        assertEquals(emptyList<String>(), offenders)
    }
}
