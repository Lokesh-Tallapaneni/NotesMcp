package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.edit.ItemAction
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit

private const val MAX_IN_FLIGHT = 4

/** How a batch went: how many items changed and, for each that did not, why. */
data class BatchResult(val succeeded: Int, val failures: Map<String, AppError>) {
    val failed: Int get() = failures.size
}

/**
 * One action on several items, done as a loop of single-item calls, at most four in flight (spec 8.2). The server's
 * bulk endpoints are not used: they cannot select by id.
 */
interface BatchEditor {
    suspend fun perform(ids: List<String>, action: ItemAction): BatchResult
}

class DefaultBatchEditor(private val editor: ItemEditor, private val afterBatch: suspend () -> Unit) : BatchEditor {
    override suspend fun perform(ids: List<String>, action: ItemAction): BatchResult {
        val gate = Semaphore(MAX_IN_FLIGHT)
        val results = coroutineScope {
            ids.distinct().map { id ->
                async { gate.withPermit { id to editor.perform(id, action, refreshAfter = false) } }
            }.awaitAll()
        }
        val failures = results.mapNotNull { (id, result) -> (result as? AppResult.Failure)?.let { id to it.error } }
        val succeeded = results.size - failures.size
        // The lists are re-read once for the whole batch, not once per item.
        if (succeeded > 0) afterBatch()
        return BatchResult(succeeded, failures.toMap())
    }
}
