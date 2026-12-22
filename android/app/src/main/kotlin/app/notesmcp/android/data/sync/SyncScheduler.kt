package app.notesmcp.android.data.sync

import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.core.connectivity.ConnectivityMonitor
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.repository.CountsRepository
import app.notesmcp.android.data.repository.TaskRepository
import app.notesmcp.android.data.repository.TodayRepository
import java.util.concurrent.ConcurrentHashMap
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

/** The screens that keep themselves fresh while visible, with the extra work each one does. */
enum class RefreshTarget { TODAY, TASKS }

private const val TODAY_INTERVAL_MS = 60_000L
private const val TASKS_INTERVAL_MS = 300_000L

/** After an item change the read waits this long, so a burst of edits elsewhere ends in one read. */
private const val ITEM_CHANGE_SETTLE_MS = 1_500L

private const val NANOS_PER_MS = 1_000_000L

/** While the live stream is up its events start every read, so the timer is only a safety net. */
private const val LIVE_SAFETY_INTERVAL_MS = 900_000L

/** A saved answer younger than this is not fetched again just because a screen became visible. */
const val FRESH_ENOUGH_MS = 30_000L

/**
 * The one place that decides when data is refreshed (spec 7.2). A visible screen calls [keepFresh]; it refreshes
 * at once and then on a timer, but only while the server is reachable and the key is accepted, and straight away
 * when that becomes true again, and soon after the live stream says items changed. While the stream is up the timer
 * waits [LIVE_SAFETY_INTERVAL_MS] instead, and a dropped stream brings the screen's own cadence back at once. Screens
 * never choose the cadence.
 */
class SyncScheduler(
    private val connectivity: ConnectivityMonitor,
    private val today: TodayRepository,
    private val tasks: TaskRepository,
    private val counts: CountsRepository,
    private val keyRejected: StateFlow<Boolean>,
    private val itemChanges: Flow<Unit> = emptyFlow(),
    private val liveConnected: StateFlow<Boolean> = MutableStateFlow(false),
    private val now: () -> Long = { System.nanoTime() / NANOS_PER_MS }
) {
    /** The reads of the screens being kept fresh now, one entry per running loop. */
    private val onScreen: MutableSet<suspend () -> AppResult<Unit>> = ConcurrentHashMap.newKeySet()

    @Volatile
    private var lastWriteAt: Long? = null

    /**
     * This phone changed something on the server: reads what is on screen again and returns when that is done, so the
     * screen never shows the old state after the write. Lists not on screen are read when next shown, even if their
     * saved answer is younger than [FRESH_ENOUGH_MS]. The bar's counts are the caller's to read, once.
     */
    suspend fun afterLocalWrite() {
        lastWriteAt = now()
        coroutineScope { onScreen.toList().forEach { read -> launch { read() } } }
    }

    /** Whether this phone wrote something after an answer [ageMs] old was saved. */
    private fun writtenSince(ageMs: Long): Boolean = lastWriteAt?.let { now() - it < ageMs } ?: false

    /**
     * Whether a write's read began after an item change heard at [heardAt]: the server announces a change when it
     * commits it, so that read already has it (the phone's own write comes back this way, before its answer).
     */
    private fun readSince(heardAt: Long): Boolean = lastWriteAt?.let { it >= heardAt } ?: false

    /**
     * Suspends until cancelled (when the screen is no longer visible); each refresh result goes to [onResult].
     * [ageMs] is how old the saved answer is (null when there is none).
     */
    suspend fun keepFresh(
        target: RefreshTarget,
        ageMs: suspend () -> Long? = { null },
        onResult: (AppResult<Unit>) -> Unit
    ) {
        loop(intervalFor(target), { refresh(target) }, ageMs, afterWrite = { read(target) }, onResult)
    }

    /**
     * The same loop for any refresh action, with its own interval. An answer younger than [FRESH_ENOUGH_MS] is not
     * fetched again at once: the loop waits out the rest of the interval, so switching screens or several screens
     * sharing data at start-up do not repeat the same request. Data that [followsItems] not (saved views) is read
     * on its timer only, never after a write or an item change.
     */
    suspend fun keepFresh(
        intervalMs: Long,
        refresh: suspend () -> AppResult<Unit>,
        ageMs: suspend () -> Long? = { null },
        followsItems: Boolean = true,
        onResult: (AppResult<Unit>) -> Unit
    ) {
        loop(intervalMs, refresh, ageMs, afterWrite = refresh.takeIf { followsItems }, onResult)
    }

    private suspend fun loop(
        intervalMs: Long,
        refresh: suspend () -> AppResult<Unit>,
        ageMs: suspend () -> Long?,
        afterWrite: (suspend () -> AppResult<Unit>)?,
        onResult: (AppResult<Unit>) -> Unit
    ) {
        combine(connectivity.state, keyRejected, liveConnected) { state, rejected, live ->
            blockedBy(state, rejected) to live
        }
            .distinctUntilChanged()
            .collectLatest { (blocked, live) ->
                if (blocked != null) {
                    // Lets a screen with nothing saved leave its loading state.
                    onResult(AppResult.Failure(blocked))
                    return@collectLatest
                }
                val every = if (live) maxOf(intervalMs, LIVE_SAFETY_INTERVAL_MS) else intervalMs
                val entry: (suspend () -> AppResult<Unit>)? = afterWrite?.let { read -> { read() } }
                entry?.let { onScreen += it }
                try {
                    coroutineScope {
                        val changed = Channel<Long>(Channel.CONFLATED)
                        if (entry != null) launch { itemChanges.collect { changed.trySend(now()) } }
                        val age = ageMs()
                        if (age != null && age in 0 until FRESH_ENOUGH_MS && !writtenSince(age)) {
                            waitForNext(every - age, changed)
                        }
                        while (true) {
                            onResult(refresh())
                            waitForNext(every, changed)
                        }
                    }
                } finally {
                    entry?.let { onScreen -= it }
                }
            }
    }

    /**
     * Waits out [ms], or less when items change: then a short settle, so the changes after it fold into one read. A
     * change a write's read already has starts the wait again instead.
     */
    private suspend fun waitForNext(ms: Long, changed: Channel<Long>) {
        while (true) {
            val heardAt = withTimeoutOrNull(ms) { changed.receive() } ?: return
            delay(ITEM_CHANGE_SETTLE_MS)
            val latest = changed.tryReceive().getOrNull() ?: heardAt
            if (!readSince(latest)) return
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
        val result = read(target)
        counts.refresh()
        return result
    }

    private suspend fun read(target: RefreshTarget): AppResult<Unit> = when (target) {
        RefreshTarget.TODAY -> today.refresh()
        RefreshTarget.TASKS -> tasks.refresh()
    }

    private fun intervalFor(target: RefreshTarget) = when (target) {
        RefreshTarget.TODAY -> TODAY_INTERVAL_MS
        RefreshTarget.TASKS -> TASKS_INTERVAL_MS
    }
}
