package app.notesmcp.android.ui.designsystem

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * Every list whose rows come and go moves them the same way (rowMotion: fade in, fade out, slide to the new place),
 * and a sheet is composed whether shown or not so it can slide out. Inbox, Review, Notes, Upcoming and Archive once
 * had no row motion, and the source and tag-merge sheets vanished instead of leaving.
 */
class ListMotionTest {
    private val ui = File("src/main/kotlin/app/notesmcp/android/ui")

    private fun read(path: String) = File(ui, path).readText()

    @Test
    fun `the item lists animate their rows`() {
        val lists = listOf(
            "feature/inbox/InboxTasksScreen.kt",
            "feature/review/ReviewScreen.kt",
            "feature/notes/NotesScreen.kt",
            "feature/upcoming/UpcomingScreen.kt",
            "feature/lists/ArchiveScreen.kt",
            "feature/today/TodayScreen.kt",
            "feature/tasks/TasksScreen.kt"
        )
        assertEquals(emptyList<String>(), lists.filterNot { "rowMotion()" in read(it) })
    }

    @Test
    fun `no sheet is shown by composing it already visible`() {
        val offenders = ui.walkTopDown().filter { it.extension == "kt" }
            .filter { "BottomSheet(visible = true" in it.readText() }.map { it.name }.toList()
        assertEquals(emptyList<String>(), offenders)
    }
}
