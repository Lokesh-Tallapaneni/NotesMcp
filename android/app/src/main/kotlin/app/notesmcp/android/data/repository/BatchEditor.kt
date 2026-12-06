package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.outbox.isLocalRef
import app.notesmcp.android.data.remote.BulkAction
import app.notesmcp.android.data.remote.BulkApi
import app.notesmcp.android.data.remote.ErrorMapper
import app.notesmcp.android.data.remote.bulkAction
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
 * One action on several items. Online, with a write key, an action that has a bulk form is one call for all of them;
 * otherwise (offline, where only queueable actions wait in the outbox, or an action without a bulk form) each item is
 * its own call, at most four in flight (spec 8.2).
 */
interface BatchEditor {
    suspend fun perform(ids: List<String>, action: ItemAction): BatchResult
}

class DefaultBatchEditor(
    private val editor: ItemEditor,
    private val bulk: BulkApi,
    /** True when a call can go to the server now: online, with a key that can write. */
    private val canSendNow: () -> Boolean,
    private val afterBatch: suspend () -> Unit
) : BatchEditor {
    override suspend fun perform(ids: List<String>, action: ItemAction): BatchResult {
        val distinct = ids.distinct()
        val wire = action.bulkAction()
        val result = if (wire == null || !canSendNow() || distinct.any(::isLocalRef)) {
            itemByItem(distinct, action)
        } else {
            inOneCall(distinct, wire)
        }
        // The lists are re-read once for the whole batch, not once per item.
        if (result.succeeded > 0) afterBatch()
        return result
    }

    private suspend fun inOneCall(ids: List<String>, wire: BulkAction): BatchResult = when (val answer = bulk.apply(ids, wire)) {
        is AppResult.Success -> {
            val results = answer.value.results
            val failures = results.filterNot { it.ok }.associate { result ->
                result.id to ErrorMapper.fromItemError(result.error?.code.orEmpty(), result.error?.message.orEmpty())
            }
            BatchResult(results.count { it.ok }, failures)
        }
        is AppResult.Failure -> BatchResult(0, ids.associateWith { answer.error })
    }

    private suspend fun itemByItem(ids: List<String>, action: ItemAction): BatchResult {
        val gate = Semaphore(MAX_IN_FLIGHT)
        val results = coroutineScope {
            ids.map { id -> async { gate.withPermit { id to editor.perform(id, action, refreshAfter = false) } } }.awaitAll()
        }
        val failures = results.mapNotNull { (id, result) -> (result as? AppResult.Failure)?.let { id to it.error } }
        return BatchResult(results.size - failures.size, failures.toMap())
    }
}
