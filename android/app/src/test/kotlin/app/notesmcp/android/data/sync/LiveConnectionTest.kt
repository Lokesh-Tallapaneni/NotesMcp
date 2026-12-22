package app.notesmcp.android.data.sync

import app.notesmcp.android.data.remote.LiveFrame
import app.notesmcp.android.data.remote.LiveStream
import app.notesmcp.android.data.remote.StreamEnd
import app.notesmcp.android.domain.model.LiveEvent
import app.notesmcp.android.domain.model.UsageReadings
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class LiveConnectionTest {
    /** A stream that replays [script] in order, one entry per connection; past the end it stays open. */
    private class ScriptedStream(private val script: List<List<LiveFrame>>) : LiveStream {
        val askedWith = mutableListOf<String?>()
        var open = 0
        var mostOpenAtOnce = 0
        var endedWith = StreamEnd.DROPPED

        override suspend fun open(lastEventId: String?, onFrame: suspend (LiveFrame) -> Unit): StreamEnd {
            val index = askedWith.size
            askedWith += lastEventId
            open++
            mostOpenAtOnce = maxOf(mostOpenAtOnce, open)
            try {
                val frames = script.getOrNull(index) ?: awaitCancellation()
                frames.forEach { onFrame(it) }
                return endedWith
            } finally {
                open--
            }
        }
    }

    private val connected = LiveFrame(null, null, connected = true)

    private fun TestScope.connectionOver(stream: LiveStream) =
        LiveConnection(stream, backgroundScope, now = { testScheduler.currentTime })

    @Test
    fun `connects_on_foreground_and_closes_on_background`() = runTest {
        val stream = ScriptedStream(emptyList())
        val live = connectionOver(stream)
        runCurrent()
        assertEquals(0, stream.askedWith.size)
        live.start()
        runCurrent()
        assertEquals(1, stream.open)
        live.stop()
        runCurrent()
        assertEquals(0, stream.open)
    }

    @Test
    fun `reconnects_with_last_event_id_after_drop`() = runTest {
        val stream = ScriptedStream(listOf(listOf(connected, LiveFrame("8", null), LiveFrame("9", null))))
        val live = connectionOver(stream)
        live.start()
        runCurrent()
        assertEquals(1, stream.askedWith.size)
        advanceTimeBy(999)
        assertEquals(1, stream.askedWith.size)
        advanceTimeBy(2)
        assertEquals(listOf(null, "9"), stream.askedWith)
    }

    @Test
    fun `says it is connected from the server's hello until the stream drops or is stopped`() = runTest {
        val stream = Timed({ testScheduler.currentTime }, connectsOn = setOf(0, 1), stays = 5_000)
        val live = connectionOver(stream)
        live.start()
        runCurrent()
        assertEquals(true, live.connected.value)
        advanceTimeBy(5_001)
        assertEquals(false, live.connected.value)
        advanceTimeBy(1_000)
        assertEquals(true, live.connected.value)
        live.stop()
        runCurrent()
        assertEquals(false, live.connected.value)
    }

    /**
     * A stream that ends with [end], connecting only on the tries in [connectsOn] and then staying up for [stays] ms;
     * it notes when each try began.
     */
    private class Timed(
        private val now: () -> Long,
        private val connectsOn: Set<Int> = emptySet(),
        private val stays: Long = 0,
        private val end: StreamEnd = StreamEnd.REFUSED
    ) : LiveStream {
        val triedAt = mutableListOf<Long>()

        override suspend fun open(lastEventId: String?, onFrame: suspend (LiveFrame) -> Unit): StreamEnd {
            val connects = triedAt.size in connectsOn
            triedAt += now()
            if (connects) {
                onFrame(LiveFrame(null, null, connected = true))
                delay(stays)
            }
            return end
        }
    }

    @Test
    fun `waits 1, 2, 5, 10 then 30 seconds between failed tries`() = runTest {
        val stream = Timed({ testScheduler.currentTime })
        connectionOver(stream).start()
        advanceTimeBy(78_001)
        assertEquals(listOf(0L, 1_000L, 3_000L, 8_000L, 18_000L, 48_000L, 78_000L), stream.triedAt)
    }

    @Test
    fun `a stream that stayed up starts the waits over`() = runTest {
        val stream = Timed({ testScheduler.currentTime }, connectsOn = setOf(2), stays = 60_000)
        connectionOver(stream).start()
        advanceTimeBy(66_001)
        assertEquals(listOf(0L, 1_000L, 3_000L, 64_000L, 66_000L), stream.triedAt)
    }

    @Test
    fun `a server that accepts and drops at once keeps backing off`() = runTest {
        val stream = Timed({ testScheduler.currentTime }, connectsOn = setOf(0, 1, 2, 3))
        connectionOver(stream).start()
        advanceTimeBy(18_001)
        assertEquals(listOf(0L, 1_000L, 3_000L, 8_000L, 18_000L), stream.triedAt)
    }

    @Test
    fun `a rejected stream stops trying until the key is accepted again, and only in the foreground`() = runTest {
        val stream = Timed({ testScheduler.currentTime }, end = StreamEnd.REJECTED)
        val live = connectionOver(stream)
        live.start()
        advanceTimeBy(120_000)
        assertEquals(1, stream.triedAt.size)
        live.resume()
        runCurrent()
        assertEquals(2, stream.triedAt.size)
        live.stop()
        runCurrent()
        live.resume()
        runCurrent()
        assertEquals(2, stream.triedAt.size)
    }

    @Test
    fun `item changes and gaps tell the lists to read again, chat events do not`() = runTest {
        val stream = ScriptedStream(
            listOf(
                listOf(
                    connected,
                    LiveFrame("1", LiveEvent.ItemsChanged),
                    LiveFrame("2", LiveEvent.AgentChat("c", "post"))
                )
            )
        )
        val live = connectionOver(stream)
        var changes = 0
        backgroundScope.launch { live.itemChanges().collect { changes++ } }
        live.start()
        runCurrent()
        assertEquals(1, changes)
    }

    @Test
    fun `emits_gap_when_replay_is_impossible`() = runTest {
        // Dropped before any event had an id: what happened meanwhile cannot be asked for.
        val stream = ScriptedStream(listOf(listOf(connected), listOf(connected)))
        val live = connectionOver(stream)
        val seen = mutableListOf<LiveEvent>()
        backgroundScope.launch { live.events.collect { seen += it } }
        live.start()
        runCurrent()
        advanceTimeBy(1_001)
        assertEquals(listOf<LiveEvent>(LiveEvent.Gap), seen)
    }

    @Test
    fun `events reach subscribers and the first connection is no gap`() = runTest {
        val chat = LiveEvent.AgentChat("direct:a", "post")
        val stream = ScriptedStream(listOf(listOf(connected, LiveFrame("3", chat))))
        val live = connectionOver(stream)
        val seen = mutableListOf<LiveEvent>()
        backgroundScope.launch { live.events.collect { seen += it } }
        live.start()
        runCurrent()
        assertEquals(listOf<LiveEvent>(chat), seen)
    }

    @Test
    fun `never_opens_two_connections`() = runTest {
        val stream = ScriptedStream(emptyList())
        val live = connectionOver(stream)
        live.start()
        live.start()
        runCurrent()
        live.stop()
        live.start()
        runCurrent()
        assertEquals(1, stream.open)
        assertEquals(1, stream.mostOpenAtOnce)
    }

    @Test
    fun `coming back to the foreground resumes from the last id`() = runTest {
        val gate = CompletableDeferred<Unit>()
        val stream = object : LiveStream {
            val askedWith = mutableListOf<String?>()

            override suspend fun open(lastEventId: String?, onFrame: suspend (LiveFrame) -> Unit): StreamEnd {
                askedWith += lastEventId
                onFrame(LiveFrame("21", null))
                gate.await()
                return StreamEnd.DROPPED
            }
        }
        val live = connectionOver(stream)
        live.start()
        runCurrent()
        live.stop()
        live.start()
        runCurrent()
        assertEquals(listOf(null, "21"), stream.askedWith)
    }

    @Test
    fun `chat lists and badges follow chat events, agent states and gaps, not every progress piece`() {
        assertEquals(true, LiveEvent.AgentChat("direct:a", "post").changesChats())
        assertEquals(true, LiveEvent.AgentSession("a1", "working").changesChats())
        assertEquals(true, LiveEvent.Gap.changesChats())
        val piece = LiveEvent.AgentProgress("a1", "t1", "direct:a", "Hel", "", emptyList(), 0, part = 1, done = false)
        assertEquals(false, piece.changesChats())
        assertEquals(true, piece.copy(done = true).changesChats())
        // CPU and memory every two seconds change numbers, not the lists.
        val reading = LiveEvent.AgentUsage(UsageReadings(emptyMap(), emptyMap(), null))
        assertEquals(false, reading.changesChats())
        assertEquals(false, LiveEvent.ItemsChanged.changesChats())
    }
}
