package app.notesmcp.android.data.remote

import app.notesmcp.android.domain.model.LiveEvent
import app.notesmcp.android.domain.model.StepOutcome
import app.notesmcp.android.domain.model.ToolAsk
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.test.runTest
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Test

class LiveEventsTest {
    private lateinit var server: MockWebServer
    private lateinit var live: LiveEvents
    private var key: String? = "nmcp_abc.secret"

    @Before
    fun setUp() {
        server = MockWebServer().apply { start() }
        val connection = object : Connection {
            override fun baseUrl(): String? = server.url("/").toString()

            override fun apiKey(): String? = key
        }
        live = LiveEvents(OkHttpClient(), connection, Dispatchers.IO)
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    private fun stream(text: String) = server.enqueue(
        MockResponse().setHeader("Content-Type", "text/event-stream").setBody(text)
    )

    private suspend fun read(lastEventId: String? = null): Pair<StreamEnd, List<LiveFrame>> {
        val frames = mutableListOf<LiveFrame>()
        val end = live.open(lastEventId) { frames += it }
        return end to frames
    }

    @Test
    fun `the events this app reads are decoded, with their ids`() = runTest {
        stream(
            """
            event: connected
            data: {"seq": 7}

            : keepalive

            id: 8
            event: agent_chat
            data: {"type": "agent_chat", "chat": "direct:Kp3Lr7Qa", "change": "post", "seq": 8}

            id: 9
            event: agent_progress
            data: {"type": "agent_progress", "agent": "a1", "turn": "t1", "chat": "direct:Kp3Lr7Qa",
            data: "text": "Hel", "thinking": "", "steps": [{"id": "s1", "label": "Read a.py", "outcome": "done"}],
            data: "more_steps": 0, "part": 4, "done": false, "html": "<p>x</p>", "stable_lines": 2,
            data: "asking": {"id": "k1", "label": "Run npm test", "detail": "npm test"}, "seq": 9}

            id: 10
            event: agent_session
            data: {"type": "agent_session", "id": "a1", "state": "working", "seq": 10}

            id: 11
            event: item_changed
            data: {"type": "item_changed", "op": "update", "seq": 11}

            """.trimIndent() + "\n\n"
        )
        val (end, frames) = read()
        assertEquals(StreamEnd.DROPPED, end)
        assertEquals(LiveFrame(null, null, connected = true), frames[0])
        assertEquals(LiveFrame("8", LiveEvent.AgentChat("direct:Kp3Lr7Qa", "post")), frames[1])
        val progress = frames[2].event as LiveEvent.AgentProgress
        assertEquals("Hel", progress.text)
        assertEquals(4, progress.part)
        assertEquals(2, progress.stableLines)
        assertEquals(ToolAsk("k1", "Run npm test", "npm test"), progress.asking)
        assertEquals(StepOutcome.DONE, progress.steps.single().outcome)
        assertEquals(LiveEvent.AgentSession("a1", "working"), frames[3].event)
        assertEquals(LiveFrame("11", LiveEvent.ItemsChanged), frames[4])
    }

    @Test
    fun `emits_gap_when_replay_is_impossible`() = runTest {
        stream("id: 40\nevent: item_changed\ndata: {\"op\": \"resync\", \"count\": 300, \"seq\": 40}\n\n")
        val (_, frames) = read(lastEventId = "12")
        assertEquals(LiveFrame("40", LiveEvent.Gap), frames.single())
    }

    @Test
    fun `the key goes in the header and the last id seen asks for what was missed`() = runTest {
        stream("event: connected\ndata: {\"seq\": 3}\n\n")
        read(lastEventId = "12")
        val request = server.takeRequest()
        assertEquals("/api/v1/events", request.path)
        assertEquals("Bearer nmcp_abc.secret", request.getHeader("Authorization"))
        assertEquals("12", request.getHeader("Last-Event-ID"))
        assertEquals("text/event-stream", request.getHeader("Accept"))
    }

    @Test
    fun `a key the server turns away, or a server without the stream, is told apart from a busy server`() = runTest {
        listOf(401, 403, 404).forEach {
            server.enqueue(MockResponse().setResponseCode(it).setBody("{}"))
            assertEquals(it.toString(), StreamEnd.REJECTED, read().first)
        }
    }

    @Test
    fun `a run of an automation that changed is told`() = runTest {
        val data = """{"type": "agent_run", "id": "r1", "automation": "a1", "status": "waiting", "seq": 6}"""
        stream("id: 6\nevent: agent_run\ndata: $data\n\n")
        assertEquals(LiveFrame("6", LiveEvent.AgentRunChanged("r1", "waiting")), read().second.single())
    }

    @Test
    fun `several runs that ended together are one event without a run`() = runTest {
        val data = """{"type": "agent_run", "id": null, "automation": null, "status": "skipped", "seq": 7}"""
        stream("id: 7\nevent: agent_run\ndata: $data\n\n")
        assertEquals(LiveFrame("7", LiveEvent.AgentRunChanged(null, "skipped")), read().second.single())
    }

    @Test
    fun `a refused stream says so and a phone with no key does not connect`() = runTest {
        server.enqueue(MockResponse().setResponseCode(503).setHeader("Retry-After", "30").setBody("{}"))
        assertEquals(StreamEnd.REFUSED, read().first)
        key = null
        assertEquals(StreamEnd.NO_SERVER, read().first)
        assertEquals(1, server.requestCount)
    }

    @Test
    fun `an event this app reads but cannot decode is skipped, keeping its id`() = runTest {
        stream("id: 5\nevent: agent_chat\ndata: {\"type\": \"agent_chat\"}\n\n")
        assertEquals(LiveFrame("5", null), read().second.single())
    }
}
