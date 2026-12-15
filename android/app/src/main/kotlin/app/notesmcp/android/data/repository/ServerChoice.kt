package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import java.util.concurrent.atomic.AtomicInteger
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.async
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/**
 * A setting chosen once for the web and the phone, shown on the phone at once and saved on the server.
 *
 * Saves go out one at a time in [scope], so they are stored in the order chosen and a screen that closes mid-save
 * does not stop one halfway. Only the newest choice repaints when its save ends: with the server's answer, or with
 * the last value the server took if it was refused. A refresh read while a save is running is not applied.
 */
internal class ServerChoice<T : Any>(
    private val scope: CoroutineScope,
    private val current: () -> T,
    private val show: (T) -> Unit
) {
    private val choices = AtomicInteger()
    private val pending = AtomicInteger()
    private val saving = Mutex()

    @Volatile private var saved: T? = null

    /** Applies [read] from the server unless a choice was made or is being saved since [asked]. */
    suspend fun refresh(read: suspend () -> AppResult<T>): AppResult<T> {
        val asked = choices.get()
        return read().also { result ->
            if (result is AppResult.Success && pending.get() == 0 && choices.get() == asked) {
                saved = result.value
                show(result.value)
            }
        }
    }

    /** Shows [value] and saves it with [send], which answers the value the server stored. */
    suspend fun choose(value: T, send: suspend (T) -> AppResult<T>): AppResult<Unit> {
        if (saved == null) saved = current()
        val mine = choices.incrementAndGet()
        pending.incrementAndGet()
        show(value)
        return scope.async {
            try {
                saving.withLock { settle(send(value), mine) }
            } finally {
                pending.decrementAndGet()
            }
        }.await()
    }

    private fun settle(answer: AppResult<T>, mine: Int): AppResult<Unit> {
        val newest = choices.get() == mine
        return when (answer) {
            is AppResult.Success -> {
                saved = answer.value
                if (newest && current() != answer.value) show(answer.value)
                AppResult.Success(Unit)
            }
            is AppResult.Failure -> {
                if (newest) saved?.let(show)
                answer
            }
        }
    }
}
