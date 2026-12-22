package app.notesmcp.android.ui.navigation

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * A resource's `observe()` builds a new Flow each call, and `collectAsStateWithLifecycle` restarts on a new Flow: one
 * called inline in composition re-queries the database and decodes the saved answer on every recomposition. It is
 * remembered instead.
 */
class ObservedFlowsAreRememberedTest {
    @Test
    fun `no composable collects an observe call made inline`() {
        val inline = File("src/main/kotlin").walk()
            .filter { it.extension == "kt" }
            .flatMap { file ->
                file.readLines().withIndex()
                    .filter { (_, line) -> ".observe().collectAsState" in line }
                    .map { (at, _) -> "${file.name}:${at + 1}" }
            }
            .toList()
        assertEquals(emptyList<String>(), inline)
    }
}
