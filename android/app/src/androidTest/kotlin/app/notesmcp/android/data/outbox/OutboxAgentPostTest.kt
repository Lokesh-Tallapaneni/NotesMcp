package app.notesmcp.android.data.outbox

import android.content.Context
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.core.time.IdGenerator
import app.notesmcp.android.data.local.AppDatabase
import app.notesmcp.android.data.local.OutboxState
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Connection
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.domain.model.MessageStatus
import app.notesmcp.android.domain.outbox.ActionKind
import java.time.Instant
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import okhttp3.mockwebserver.SocketPolicy
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

/** A message to an agent chat goes through the outbox: queued first, sent in order, never twice. */
@RunWith(AndroidJUnit4::class)
class OutboxAgentPostTest {
    private lateinit var db: AppDatabase
    private lateinit var server: MockWebServer
    private lateinit var posts: AgentPostQueue
    private lateinit var processor: OutboxProcessor
    private val answers = ArrayDeque<MockResponse>()
    private val requests = mutableListOf<RecordedRequest>()
    private val bodies = mutableListOf<String>()
    private var kicks = 0
    private var canWrite = true
    private var nextId = 0
    private val chat = "group:01JF1GROUP0000000000000001"

    @Before
    fun setUp() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        db = Room.inMemoryDatabaseBuilder(context, AppDatabase::class.java).allowMainThreadQueries().build()
        server = MockWebServer().apply {
            dispatcher = object : Dispatcher() {
                override fun dispatch(request: RecordedRequest): MockResponse {
                    requests += request
                    bodies += request.body.clone().readUtf8()
                    return answers.removeFirstOrNull() ?: MockResponse().setResponseCode(404).setBody("{}")
                }
            }
            start()
        }
        val dispatchers = object : AppDispatchers {
            override val main: CoroutineDispatcher = Dispatchers.Unconfined
            override val io: CoroutineDispatcher = Dispatchers.IO
            override val default: CoroutineDispatcher = Dispatchers.Default
        }
        val connection = object : Connection {
            override fun baseUrl() = "http://127.0.0.1:${server.port}/"

            override fun apiKey() = "nmcp_test.key"
        }
        val api = NotesApi(ApiClient(OkHttpClient(), connection, dispatchers))
        val clock = AppClock { Instant.parse("2026-12-13T10:00:00Z") }
        val env = OutboxEnvironment(clock, IdGenerator { "id${++nextId}" })
        val json = ApiClient.defaultJson
        posts = AgentPostQueue(db.outboxDao(), env, json, { canWrite }, OutboxKick { kicks++ })
        processor = OutboxProcessor(api, db.outboxDao(), db.itemDao(), clock, json, {}, {})
    }

    @After
    fun tearDown() {
        server.shutdown()
        db.close()
    }

    private fun fixture(name: String) =
        checkNotNull(javaClass.getResourceAsStream("/$name.json")).bufferedReader().use { it.readText() }

    private fun posted() = MockResponse().setResponseCode(201).setBody(fixture("agent_chat_post"))

    private fun onPhone() = runBlocking { posts.observe(chat).first() }

    private fun keyOf(index: Int) = Regex("\"idempotency_key\":\"([^\"]+)\"").find(bodies[index])!!.groupValues[1]

    @Test
    fun aMessageWrittenOfflineIsQueuedAndShownAsSending() = runBlocking {
        posts.enqueue(chat, "Release", "  Ship it  ", replyTo = "01JF1POSTANSWER00000000001")
        assertEquals(0, requests.size)
        assertEquals(1, kicks)
        val post = onPhone().single()
        assertEquals("Ship it", post.body)
        assertTrue(post.mine)
        assertEquals(MessageStatus.SENDING, post.status)
        assertEquals("01JF1POSTANSWER00000000001", post.replyTo)
        assertTrue(posts.observe("direct:other").first().isEmpty())
    }

    @Test
    fun theQueueNamesTheChatTheMessageIsFor() = runBlocking {
        posts.enqueue(chat, "Release", "Ship it", replyTo = null)
        val action = db.outboxDao().observeOpen().first().single().toAction(ApiClient.defaultJson)
        assertEquals(ActionKind.MESSAGE, action.kind)
        assertEquals("Release: Ship it", action.title)
    }

    @Test
    fun onReconnectItIsSentWithItsKeyAndLeavesThePhone() = runBlocking {
        posts.enqueue(chat, "Release", "Ship it", replyTo = null)
        answers += posted()
        assertTrue(processor.processAll().finished)
        assertEquals("POST", requests.single().method)
        assertEquals("/api/v1/agent-chats/$chat/posts", requests.single().path)
        assertTrue(bodies.single().contains("\"body\":\"Ship it\""))
        assertEquals("id2", keyOf(0))
        assertTrue(onPhone().isEmpty())
        assertEquals("01JF1POSTMINE0000000000001", db.outboxDao().get(1)!!.serverId)
    }

    @Test
    fun agentsPickedFromTheMenuAreSentByIdAndNoneIsLeftOut() = runBlocking {
        posts.enqueue(chat, "Release", "@Planner ship it", replyTo = null, mentions = listOf("Kp3Lr7Qa"))
        posts.enqueue(chat, "Release", "Ship it", replyTo = null)
        answers += posted()
        answers += posted()
        assertTrue(processor.processAll().finished)
        assertTrue(bodies[0].contains("\"mentions\":[\"Kp3Lr7Qa\"]"))
        assertFalse(bodies[1].contains("mentions"))
    }

    @Test
    fun anAnswerLostOnTheWayIsSentAgainWithTheSameKey() = runBlocking {
        posts.enqueue(chat, "Release", "Ship it", replyTo = null)
        answers += MockResponse().setSocketPolicy(SocketPolicy.DISCONNECT_AFTER_REQUEST)
        processor.processAll()
        assertEquals(OutboxState.PENDING.name, db.outboxDao().get(1)!!.state)
        db.outboxDao().update(db.outboxDao().get(1)!!.copy(nextAttemptAt = null))
        answers += posted()
        processor.processAll()
        assertEquals(2, requests.size)
        assertEquals(keyOf(0), keyOf(1))
        assertTrue(onPhone().isEmpty())
    }

    @Test
    fun aMessageTheServerRefusesStaysAsFailedInsteadOfVanishing() = runBlocking {
        posts.enqueue(chat, "Release", "Ship it", replyTo = null)
        answers += MockResponse().setResponseCode(422).setBody(fixture("error_422_validation"))
        processor.processAll()
        val post = onPhone().single()
        assertEquals(MessageStatus.FAILED, post.status)
        assertEquals(OutboxState.NEEDS_ATTENTION.name, db.outboxDao().get(1)!!.state)
    }

    @Test
    fun aBlankMessageOrAReadOnlyKeyQueuesNothing() = runBlocking {
        assertTrue((posts.enqueue(chat, "Release", "   ", null) as AppResult.Failure).error is AppError.Validation)
        canWrite = false
        assertEquals(
            AppError.NotAllowed(AppError.NotAllowed.Reason.READ_ONLY_KEY),
            (posts.enqueue(chat, "Release", "Ship it", null) as AppResult.Failure).error
        )
        assertTrue(onPhone().isEmpty())
        assertEquals(0, kicks)
    }
}
