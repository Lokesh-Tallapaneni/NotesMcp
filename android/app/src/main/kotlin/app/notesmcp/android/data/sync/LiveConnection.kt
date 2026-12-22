package app.notesmcp.android.data.sync

import app.notesmcp.android.data.remote.LiveFrame
import app.notesmcp.android.data.remote.LiveStream
import app.notesmcp.android.data.remote.StreamEnd
import app.notesmcp.android.domain.model.LiveEvent
import app.notesmcp.android.domain.model.UsageReadings
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.filter
import kotlinx.coroutines.flow.filterIsInstance
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch

/** Seconds between tries after a drop or a refusal; a stream that connected starts the list over. */
private val BACKOFF_MS = listOf(1_000L, 2_000L, 5_000L, 10_000L, 30_000L)

/** A stream that stayed up this long counts as working, so the next drop starts the waits over. */
private const val STEADY_MS = 30_000L

private const val NANOS_PER_MS = 1_000_000L

/** Events kept for a subscriber that falls behind before the oldest are dropped. */
private const val BUFFERED_EVENTS = 64

/**
 * The live connection while the app is in the foreground: at most one stream, opened by [start] and closed by
 * [stop]. After a drop it reconnects with the id of the last event it saw, so the server sends what was missed;
 * when that cannot be done it emits [LiveEvent.Gap] so the screens read again. A key the server turns away stops it
 * until [resume] (the key accepted again) or the next [start].
 */
class LiveConnection(
    private val stream: LiveStream,
    private val scope: CoroutineScope,
    private val now: () -> Long = { System.nanoTime() / NANOS_PER_MS }
) {
    private val flow = MutableSharedFlow<LiveEvent>(
        extraBufferCapacity = BUFFERED_EVENTS,
        onBufferOverflow = BufferOverflow.DROP_OLDEST
    )
    val events: SharedFlow<LiveEvent> = flow.asSharedFlow()

    private val up = MutableStateFlow(false)

    /** True while a stream is open and the server said hello, so item events will arrive. */
    val connected: StateFlow<Boolean> = up.asStateFlow()

    private var job: Job? = null
    private var lastEventId: String? = null
    private var connectedBefore = false
    private var foreground = false

    /** A chat, an agent or the badge may have changed: a chat event, an agent's state, or a gap. */
    fun chatChanges(): Flow<Unit> = events.filter { it.changesChats() }.map { }

    /** Items were written on the server, or events were missed: the visible lists should be read again. */
    fun itemChanges(): Flow<Unit> = events.filter { it == LiveEvent.ItemsChanged || it == LiveEvent.Gap }.map { }

    /** Each running conversation's CPU and memory, as the server reads them. */
    fun usage(): Flow<UsageReadings> = events.filterIsInstance<LiveEvent.AgentUsage>().map { it.readings }

    @Synchronized
    fun start() {
        foreground = true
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
        foreground = false
        job?.cancel()
    }

    /** The key was accepted again: open the stream a rejection stopped, if the app is in the foreground. */
    @Synchronized
    fun resume() {
        if (foreground) start()
    }

    private suspend fun keepOpen() {
        try {
            reconnect()
        } finally {
            up.value = false
        }
    }

    private suspend fun reconnect() {
        var failures = 0
        while (true) {
            var connectedAt: Long? = null
            val end = stream.open(lastEventId) { frame -> if (receive(frame)) connectedAt = now() }
            up.value = false
            if (end == StreamEnd.REJECTED) return
            // Only a stream that stayed up resets the waits; one that drops as it connects keeps backing off.
            if (stayedUp(connectedAt)) failures = 0
            delay(BACKOFF_MS[minOf(failures, BACKOFF_MS.lastIndex)])
            failures++
        }
    }

    private fun stayedUp(connectedAt: Long?): Boolean = connectedAt != null && now() - connectedAt >= STEADY_MS

    /** Passes one frame on; true when it is the server's hello. */
    private suspend fun receive(frame: LiveFrame): Boolean {
        if (frame.connected) {
            // Without an id the server cannot know what this phone missed since it last listened.
            if (connectedBefore && lastEventId == null) flow.emit(LiveEvent.Gap)
            connectedBefore = true
            up.value = true
        }
        frame.id?.let { lastEventId = it }
        frame.event?.let { flow.emit(it) }
        return frame.connected
    }
}

/** Progress only grows an answer on the open chat and item changes are for item lists; the rest can change chats. */
internal fun LiveEvent.changesChats(): Boolean = when (this) {
    is LiveEvent.AgentProgress -> done
    // Readings every two seconds change numbers only; the lists are not read again for them.
    is LiveEvent.AgentUsage -> false
    LiveEvent.ItemsChanged -> false
    else -> true
}
