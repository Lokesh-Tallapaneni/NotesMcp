package app.notesmcp.android.ui.navigation

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Test

/** Each task list has its own batch runner, so a toast or a busy batch never carries to another list (MOB-021). */
class BatchPerListTest {
    private val screens = File("src/main/kotlin/app/notesmcp/android/ui/navigation/Screens.kt").readText()

    @Test
    fun `the batch runner is made in one place, keyed by its list`() {
        assertEquals(1, Regex("""batchActionsFactory\(\)""").findAll(screens).count())
        assertEquals(1, Regex(""""batch:\${'$'}scope:\${'$'}list"""").findAll(screens).count())
    }

    @Test
    fun `no two lists share a batch runner`() {
        val lists = Regex("""(?:batchModel\(container, scope, |rememberTaskSelecting\(container, scope, )"([^"]+)"""")
            .findAll(screens).map { it.groupValues[1] }.toList()
        assertEquals(lists.distinct(), lists)
        assertEquals(setOf("today", "tasks", "archive", "inbox", "upcoming", "project:${'$'}{route.id}"), lists.toSet())
    }
}
