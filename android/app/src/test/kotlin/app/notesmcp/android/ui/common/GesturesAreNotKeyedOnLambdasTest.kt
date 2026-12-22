package app.notesmcp.android.ui.common

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * `pointerInput(key)` restarts its gesture detector whenever the key changes, and a lambda passed from a composable
 * is a new object on every recomposition: a long press on a chat message that is streaming never reached its
 * timeout. A handler is read through `rememberUpdatedState` and the detector keyed on something stable instead.
 */
class GesturesAreNotKeyedOnLambdasTest {
    private val keyedOnHandler = Regex("""pointerInput\(\s*on[A-Z]\w*\s*[,)]""")

    @Test
    fun `no gesture detector is keyed on an on-handler lambda`() {
        val keyed = File("src/main/kotlin").walk()
            .filter { it.extension == "kt" }
            .flatMap { file ->
                file.readLines().withIndex()
                    .filter { (_, line) -> keyedOnHandler.containsMatchIn(line) }
                    .map { (at, _) -> "${file.name}:${at + 1}" }
            }
            .toList()
        assertEquals(emptyList<String>(), keyed)
    }
}
