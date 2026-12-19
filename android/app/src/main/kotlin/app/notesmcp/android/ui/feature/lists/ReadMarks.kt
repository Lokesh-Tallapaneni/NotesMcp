package app.notesmcp.android.ui.feature.lists

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch

/**
 * Sends a chat's read mark, one at a time. A mark asked for while one is on its way runs once that one is done, so a
 * message that came in meanwhile is marked too; asking again during that run never builds a queue of more than one.
 */
internal class ReadMarks(private val scope: CoroutineScope, private val mark: suspend () -> Unit) {
    private var sending = false
    private var again = false

    fun request() {
        if (sending) {
            again = true
            return
        }
        sending = true
        scope.launch {
            // Cleared however the mark ends, so a failed one never blocks every later mark.
            try {
                mark()
            } finally {
                sending = false
            }
            if (again) {
                again = false
                request()
            }
        }
    }
}
