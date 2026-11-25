package app.notesmcp.android.data.sync

import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.core.connectivity.ConnectivityMonitor
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.repository.CountsRepository
import app.notesmcp.android.data.repository.TaskRepository
import app.notesmcp.android.data.repository.TodayRepository
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged

/** The screens that keep themselves fresh while visible, with the extra work each one does. */
enum class RefreshTarget { TODAY, TASKS }

private const val TODAY_INTERVAL_MS = 60_000L
private const val TASKS_INTERVAL_MS = 300_000L

/** A saved answer younger than this is not fetched again just because a screen became visible. */
const val FRESH_ENOUGH_MS = 30_000L

/**
 * The one place that decides when data is refreshed (spec 7.2). A visible screen calls [keepFresh]; it refreshes
 * at once and then on a timer, but only while the server is reachable and the key is accepted, and straight away
 * when that becomes true again. Screens never choose the cadence.
 */
class SyncScheduler(
    private val connectivity: ConnectivityMonitor,
    private val today: TodayRepository,
    private val tasks: TaskRepository,
    private val counts: CountsRepository,
    private val keyRejected: StateFlow<Boolean>
) {
    /**
     * Suspends until cancelled (when the screen is no longer visible); each refresh result goes to [onResult].
     * [ageMs] is how old the saved answer is (null when there is none).
     */
    suspend fun keepFresh(
        target: RefreshTarget,
        ageMs: suspend () -> Long? = { null },
        onResult: (AppResult<Unit>) -> Unit
    ) {
        keepFresh(intervalFor(target), { refresh(target) }, ageMs, onResult)
    }

    /**
     * The same loop for any refresh action, with its own interval. An answer younger than [FRESH_ENOUGH_MS] is not
     * fetched again at once: the loop waits out the rest of the interval, so switching screens or several screens
     * sharing data at start-up do not repeat the same request.
     */
    suspend fun keepFresh(
        intervalMs: Long,
        refresh: suspend () -> AppResult<Unit>,
        ageMs: suspend () -> Long? = { null },
        onResult: (AppResult<Unit>) -> Unit
    ) {
        combine(connectivity.state, keyRejected) { state, rejected -> blockedBy(state, rejected) }
            .distinctUntilChanged()
            .collectLatest { blocked ->
                if (blocked != null) {
                    // Lets a screen with nothing saved leave its loading state.
                    onResult(AppResult.Failure(blocked))
                    return@collectLatest
                }
                val age = ageMs()
                if (age != null && age in 0 until FRESH_ENOUGH_MS) delay(intervalMs - age)
                while (true) {
                    onResult(refresh())
                    delay(intervalMs)
                }
            }
    }

    private fun blockedBy(state: ConnectionState, rejected: Boolean): AppError? = when {
        rejected -> AppError.Unauthorized
        state != ConnectionState.ONLINE -> AppError.Offline
        else -> null
    }

    /** Pull-to-refresh and the Retry buttons. */
    suspend fun refreshNow(target: RefreshTarget): AppResult<Unit> = refresh(target)

    suspend fun refreshNow(refresh: suspend () -> AppResult<Unit>): AppResult<Unit> = refresh()

    private suspend fun refresh(target: RefreshTarget): AppResult<Unit> {
        val result = when (target) {
            RefreshTarget.TODAY -> today.refresh()
            RefreshTarget.TASKS -> tasks.refresh()
        }
        counts.refresh()
        return result
    }

    private fun intervalFor(target: RefreshTarget) = when (target) {
        RefreshTarget.TODAY -> TODAY_INTERVAL_MS
        RefreshTarget.TASKS -> TASKS_INTERVAL_MS
    }
}
