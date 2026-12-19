package app.notesmcp.android.data.remote

import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.remote.dto.AgentGroupCreateRequestDto
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.test.runTest
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class AgentsApiTest {
    private lateinit var server: MockWebServer
    private lateinit var api: AgentsApi

    private val dispatchers = object : AppDispatchers {
        override val main: CoroutineDispatcher = Dispatchers.Unconfined
        override val io: CoroutineDispatcher = Dispatchers.Unconfined
        override val default: CoroutineDispatcher = Dispatchers.Unconfined
    }

    private fun connection() = object : Connection {
        override fun baseUrl(): String = server.url("/").toString()

        override fun apiKey(): String = "nmcp_abc.secret"
    }

    @Before
    fun setUp() {
        server = MockWebServer().apply { start() }
        api = AgentsApi(ApiClient(OkHttpClient(), connection(), dispatchers))
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    @Test
    fun `the chats are read from their page route`() = runTest {
        server.enqueue(MockResponse().setBody(Fixtures.load("agent_chats_list")))
        val result = (api.chats() as AppResult.Success).value
        assertTrue(result.allowed)
        assertTrue(result.recent.isNotEmpty())
        assertEquals("/api/ui/agent-chats/list", server.takeRequest().requestUrl!!.encodedPath)
    }

    @Test
    fun `a key that may not manage agents gets no section, not a failed page`() = runTest {
        server.enqueue(MockResponse().setResponseCode(403).setBody(Fixtures.load("error_403_scope_admin_needed")))
        val result = (api.chats() as AppResult.Success).value
        assertEquals(false, result.allowed)
        assertTrue(result.recent.isEmpty() && result.older.isEmpty())
    }

    @Test
    fun `a new group answers with its first conversation`() = runTest {
        server.enqueue(MockResponse().setResponseCode(201).setBody(Fixtures.load("agent_group_created")))
        val request = AgentGroupCreateRequestDto("Launch", listOf("0W2UFm9F", "s5XyitYJ"), "approve")
        val made = (api.createGroup(request) as AppResult.Success).value
        assertEquals("group", made.chat.kind)
        assertEquals("Launch", made.chat.title)
        assertEquals("/api/v1/agent-groups", server.takeRequest().requestUrl!!.encodedPath)
    }

    @Test
    fun `a server failure is still a failure`() = runTest {
        server.enqueue(MockResponse().setResponseCode(500).setBody("{}"))
        val result = api.chats()
        assertTrue(result is AppResult.Failure && result.error is AppError.ServerTrouble)
    }
}
