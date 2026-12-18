package app.notesmcp.android.data.repository

import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.errorOrNull
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.CommentsApi
import app.notesmcp.android.data.remote.Connection
import app.notesmcp.android.data.remote.Fixtures
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.test.runTest
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Test

class RecordCommentsTest {
    private lateinit var server: MockWebServer
    private lateinit var comments: RecordComments
    private var online = true

    private val dispatchers = object : AppDispatchers {
        override val main: CoroutineDispatcher = Dispatchers.Unconfined
        override val io: CoroutineDispatcher = Dispatchers.Unconfined
        override val default: CoroutineDispatcher = Dispatchers.Unconfined
    }

    @Before
    fun setUp() {
        server = MockWebServer().apply { start() }
        val connection = object : Connection {
            override fun baseUrl(): String? = server.url("/").toString()

            override fun apiKey(): String? = "nmcp_abc.secret"
        }
        comments =
            DefaultRecordComments(CommentsApi(ApiClient(OkHttpClient(), connection, dispatchers)), { true }, { online })
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    private fun reply(code: Int, body: String) = server.enqueue(MockResponse().setResponseCode(code).setBody(body))

    private fun request(): String = server.takeRequest().let { "${it.method} ${it.path} ${it.body.readUtf8()}" }

    @Test
    fun `a record's thread is read and changed on its own routes`() = runTest {
        reply(200, Fixtures.load("item_comments_local"))
        reply(201, "{}")
        reply(200, "{}")
        reply(204, "")
        reply(200, "{}")
        assertEquals(2, (comments.list("r1") as AppResult.Success).value.size)
        comments.apply("r1", RecordCommentChange.Add(" Called "))
        comments.apply("r1", RecordCommentChange.Edit("c1", "Called twice", "Called"))
        comments.apply("r1", RecordCommentChange.Delete("c1"))
        comments.apply("r1", RecordCommentChange.Restore("c1"))
        assertEquals("GET /api/v1/records/r1/comments?limit=100 ", request())
        assertEquals("""POST /api/v1/comments {"record_id":"r1","body":"Called"}""", request())
        assertEquals("""PATCH /api/v1/records/r1/comments/c1 {"body":"Called twice"}""", request())
        assertEquals("DELETE /api/v1/records/r1/comments/c1 ", request())
        assertEquals("POST /api/v1/records/r1/comments/c1/restore {}", request())
    }

    @Test
    fun `an empty comment or no connection is refused before anything is sent`() = runTest {
        assertEquals(
            AppError.Validation("body", "must not be empty"),
            comments.apply("r1", RecordCommentChange.Add("  ")).errorOrNull()
        )
        online = false
        assertEquals(
            AppError.NotAllowed(AppError.NotAllowed.Reason.OFFLINE),
            comments.apply("r1", RecordCommentChange.Delete("c1")).errorOrNull()
        )
        assertEquals(0, server.requestCount)
    }
}
