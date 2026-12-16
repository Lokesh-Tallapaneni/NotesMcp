package app.notesmcp.android.data.repository

import android.content.Context
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.core.time.IdGenerator
import app.notesmcp.android.data.local.AppDatabase
import app.notesmcp.android.data.outbox.AgentPostQueue
import app.notesmcp.android.data.outbox.OutboxEnvironment
import app.notesmcp.android.data.outbox.OutboxKick
import app.notesmcp.android.data.remote.AgentsApi
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Connection
import app.notesmcp.android.domain.model.ChatMode
import app.notesmcp.android.domain.model.StepOutcome
import java.time.Instant
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class AgentChatsRepositoryTest {
    private lateinit var db: AppDatabase
    private lateinit var server: MockWebServer
    private lateinit var chats: AgentSessionsRepository
    private val chat = "group:01JF1GROUP0000000000000001"

    @Before
    fun setUp() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        db = Room.inMemoryDatabaseBuilder(context, AppDatabase::class.java).allowMainThreadQueries().build()
        server = MockWebServer().apply { start() }
        val dispatchers = object : AppDispatchers {
            override val main: CoroutineDispatcher = Dispatchers.Unconfined
            override val io: CoroutineDispatcher = Dispatchers.IO
            override val default: CoroutineDispatcher = Dispatchers.Default
        }
        val connection = object : Connection {
            override fun baseUrl() = server.url("/").toString()

            override fun apiKey() = "nmcp_test.key"
        }
        val clock = AppClock { Instant.parse("2026-12-13T10:00:00Z") }
        val json = ApiClient.defaultJson
        val env = OutboxEnvironment(clock, IdGenerator { "id" })
        chats = AgentSessionsRepository(
            AgentsApi(ApiClient(OkHttpClient(), connection, dispatchers)),
            AgentPostQueue(db.outboxDao(), env, json, { true }, OutboxKick {}),
            db.snapshotDao(),
            json,
            clock,
            Dispatchers.Default
        )
    }

    @After
    fun tearDown() {
        server.shutdown()
        db.close()
    }

    private fun fixture(name: String) =
        checkNotNull(javaClass.getResourceAsStream("/$name.json")).bufferedReader().use { it.readText() }

    private fun reply(code: Int, body: String = "{}") =
        server.enqueue(MockResponse().setResponseCode(code).setBody(body))

    private fun request() = server.takeRequest().let { "${it.method} ${it.path} ${it.body.readUtf8()}" }

    @Test
    fun aChatIsSavedSoItDrawsOfflineAndForgottenWhenTheServerNoLongerHasIt() = runBlocking {
        val view = chats.chatView(chat)
        reply(200, fixture("agent_chat_view"))
        view.refresh()
        assertEquals("GET /api/ui/agent-chats/$chat/view ", request())
        assertEquals("Release", view.observe().first()!!.value.chat.title)
        reply(404, """{"code":"not_found","message":"no chat"}""")
        view.refresh()
        assertNull(view.observe().first())
    }

    @Test
    fun theChatListIsReadFromItsPageRoute() = runBlocking {
        val list = chats.chatList()
        reply(200, fixture("agent_chats_list"))
        list.refresh()
        assertEquals("GET /api/ui/agent-chats/list ", request())
        assertEquals(2, list.observe().first()!!.value.recent.size)
    }

    @Test
    fun anAnswersStepsAreReadWhenAsked() = runBlocking {
        reply(200, """{"items":[{"id":"s1","label":"Read a.py","outcome":"done"}]}""")
        val steps = (chats.steps("01JF1POSTANSWER00000000001") as AppResult.Success).value
        assertEquals("GET /api/ui/agent-chats/posts/01JF1POSTANSWER00000000001/steps ", request())
        assertEquals(StepOutcome.DONE, steps.single().outcome)
    }

    @Test
    fun approvalsQueueEditsAndTheModeGoToTheirOwnRoutes() = runBlocking {
        repeat(6) { reply(200) }
        chats.approve(listOf("m1", "m2"))
        chats.sendEdited("m1", "Ship it")
        chats.decline("m2")
        chats.editQueued("m3", "Later")
        chats.removeQueued("m3")
        chats.setMode(chat, ChatMode.AUTO, sendWaiting = true)
        assertEquals("""POST /api/v1/agent-chats/messages/approve {"ids":["m1","m2"]}""", request())
        assertEquals("""POST /api/v1/agent-chats/messages/m1/send-edited {"body":"Ship it"}""", request())
        assertEquals("POST /api/v1/agent-chats/messages/m2/decline {}", request())
        assertEquals("""PATCH /api/v1/agent-chats/messages/m3 {"body":"Later"}""", request())
        assertEquals("DELETE /api/v1/agent-chats/messages/m3 ", request())
        assertEquals("""PATCH /api/v1/agent-chats/$chat {"mode":"auto","send_waiting":true}""", request())
    }

    @Test
    fun pauseAndResumeSetThePausedFlag() = runBlocking {
        repeat(2) { reply(200) }
        chats.pause(chat)
        chats.resume(chat)
        assertEquals("""PATCH /api/v1/agent-chats/$chat {"paused":true}""", request())
        assertEquals("""PATCH /api/v1/agent-chats/$chat {"paused":false}""", request())
    }

    @Test
    fun stopAndSendNowGoesToTheChatsOwnRoute() = runBlocking {
        reply(200, """{"stopped":["Planner"]}""")
        chats.sendNow(chat)
        assertEquals("POST /api/v1/agent-chats/$chat/send-now {}", request())
    }

    @Test
    fun stopAllGoesToTheChatsOwnRoute() = runBlocking {
        reply(200, """{"stopped":["Planner","Builder"]}""")
        chats.stopAnswers(chat)
        assertEquals("POST /api/v1/agent-chats/$chat/stop-answers {}", request())
    }
}
