package app.notesmcp.android.data.outbox

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

/**
 * Discards wait out their Undo before the queued change (and an offline item's only copy) is dropped. The wait runs
 * in [scope], which outlives a page, so leaving the page does not cancel a discard; Undo inside [holdMs] keeps it.
 */
class DiscardHold(private val outbox: OutboxRepository, private val scope: CoroutineScope, private val holdMs: Long) {
    private val waiting = mutableMapOf<Long, Job>()
    private val heldIds = MutableStateFlow<Set<Long>>(emptySet())

    /** The changes waiting to be dropped; pages hide them. */
    val held: StateFlow<Set<Long>> = heldIds.asStateFlow()

    fun hold(id: Long) {
        synchronized(waiting) {
            if (id in waiting) return
            heldIds.update { it + id }
            waiting[id] = scope.launch {
                delay(holdMs)
                outbox.discard(id)
                release(id)
            }
        }
    }

    fun undo(id: Long) {
        synchronized(waiting) { waiting.remove(id)?.cancel() }
        heldIds.update { it - id }
    }

    private fun release(id: Long) {
        synchronized(waiting) { waiting.remove(id) }
        heldIds.update { it - id }
    }
}
