package app.notesmcp.android.core.dispatchers

import java.util.concurrent.atomic.AtomicLong
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/**
 * One refresh of a list at a time, so a slower earlier one can never store its shorter answer over a newer one, and
 * callers that asked before a run started share its answer instead of fetching again. [exclusive] runs other work on
 * the same state (reading one more page, counting pages) under the same lock.
 */
class SingleFlight<T> {
    private val lock = Mutex()
    private val asked = AtomicLong()
    private var answered = 0L
    private var last: T? = null

    suspend fun run(block: suspend () -> T): T {
        val mine = asked.incrementAndGet()
        return lock.withLock {
            val shared = last
            if (shared != null && answered >= mine) {
                shared
            } else {
                val startedAfter = asked.get()
                block().also {
                    last = it
                    answered = startedAfter
                }
            }
        }
    }

    suspend fun <R> exclusive(block: suspend () -> R): R = lock.withLock { block() }
}
