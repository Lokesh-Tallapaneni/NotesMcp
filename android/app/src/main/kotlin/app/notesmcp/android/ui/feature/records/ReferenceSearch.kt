package app.notesmcp.android.ui.feature.records

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.model.RecordRef
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** What a reference field's search found, or why it could not look ([problem], such as being offline). */
data class FieldMatches(val found: List<RecordRef>, val problem: AppError? = null)

/** How long typing must pause before a reference search goes to the server. */
internal const val REFERENCE_SEARCH_PAUSE_MS = 250L

/**
 * Looks up a reference field's text once typing pauses, one search per field: a new keystroke cancels the search
 * still waiting or running, so a slow earlier answer can never replace a later one.
 */
internal class ReferenceSearch(
    private val scope: CoroutineScope,
    private val pick: suspend (target: String, text: String) -> AppResult<List<RecordRef>>,
    private val show: (field: String, matches: FieldMatches) -> Unit
) {
    private val running = mutableMapOf<String, Job>()

    fun typed(field: String, target: String, text: String) {
        running[field]?.cancel()
        running[field] = scope.launch {
            delay(REFERENCE_SEARCH_PAUSE_MS)
            val matches = when (val result = pick(target, text)) {
                is AppResult.Success -> FieldMatches(result.value)
                is AppResult.Failure -> FieldMatches(emptyList(), result.error)
            }
            show(field, matches)
        }
    }

    /** Drops [field]'s search, for when a pick has been made. */
    fun stop(field: String) {
        running.remove(field)?.cancel()
    }
}
