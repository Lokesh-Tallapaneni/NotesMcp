package app.notesmcp.android.data.sync

import app.notesmcp.android.data.remote.LiveStream
import app.notesmcp.android.domain.model.LiveEvent
import app.notesmcp.android.domain.model.UsageReadings
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.filter
import kotlinx.coroutines.flow.filterIsInstance
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch

/** Seconds between tries after a drop or a refusal; a stream that connected starts the list over. */
private val BACKOFF_MS = listOf(1_000L, 2_000L, 5_000L, 10_000L, 30_000L)

/** Events kept for a subscriber that falls behind before the oldest are dropped. */
private const val BUFFERED_EVENTS = 64

/**
 * The live connection while the app is in the foreground: at most one stream, opened by [start] and closed by
 * [stop]. After a drop it reconnects with the id of the last event it saw, so the server sends what was missed;
 * when that cannot be done it emits [LiveEvent.Gap] so the screens read again.
 */
class LiveConnection(private val stream: LiveStream, private val scope: CoroutineScope) {
    private val flow = MutableSharedFlow<LiveEvent>(
        extraBufferCapacity = BUFFERED_EVENTS,
        onBufferOverflow = BufferOverflow.DROP_OLDEST
    )
    val events: SharedFlow<LiveEvent> = flow.asSharedFlow()

    private var job: Job? = null
    private var lastEventId: String? = null
    private var connectedBefore = false

    /** A chat, an agent or the badge may have changed: a chat event, an agent's state, or a gap. */
    fun chatChanges(): Flow<Unit> = events.filter { it.changesChats() }.map { }

    /** Each running conversation's CPU and memory, as the server reads them. */
    fun usage(): Flow<UsageReadings> = events.filterIsInstance<LiveEvent.AgentUsage>().map { it.readings }

    @Synchronized
    fun start() {
        if (job?.isActive == true) return
        val previous = job
        // The stream being closed must have let go before the next one opens.
        job = scope.launch {
            previous?.cancelAndJoin()
            keepOpen()
        }
    }

    @Synchronized
    fun stop() {
        job?.cancel()
    }

    private suspend fun keepOpen() {
        var failures = 0
        while (true) {
            stream.open(lastEventId) { frame ->
                if (frame.connected) {
                    // Without an id the server cannot know what this phone missed since it last listened.
                    if (connectedBefore && lastEventId == null) flow.emit(LiveEvent.Gap)
                    connectedBefore = true
                    failures = 0
                }
                frame.id?.let { lastEventId = it }
                frame.event?.let { flow.emit(it) }
            }
            delay(BACKOFF_MS[minOf(failures, BACKOFF_MS.lastIndex)])
            failures++
        }
    }
}

/** Progress only grows an answer on the open chat; everything else can change a list or a badge. */
internal fun LiveEvent.changesChats(): Boolean = when (this) {
    is LiveEvent.AgentProgress -> done
    // Readings every two seconds change numbers only; the lists are not read again for them.
    is LiveEvent.AgentUsage -> false
    else -> true
}
