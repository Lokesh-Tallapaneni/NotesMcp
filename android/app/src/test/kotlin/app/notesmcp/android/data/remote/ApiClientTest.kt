package app.notesmcp.android.data.remote

import app.notesmcp.android.core.connectivity.API_REVISION_HEADER
import app.notesmcp.android.core.connectivity.ApiMismatch
import app.notesmcp.android.core.connectivity.ApiRevisionWatch
import app.notesmcp.android.core.connectivity.RequestObserver
import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.errorOrNull
import app.notesmcp.android.core.result.getOrNull
import app.notesmcp.android.core.time.ServerTimeClock
import app.notesmcp.android.data.remote.dto.CreateItemRequestDto
import java.io.File
import java.time.Instant
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.test.runTest
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.SocketPolicy
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class ApiClientTest {
    private lateinit var server: MockWebServer
    private var key: String? = "nmcp_abc.secret"

    private val dispatchers = object : AppDispatchers {
        override val main: CoroutineDispatcher = Dispatchers.Unconfined
        override val io: CoroutineDispatcher = Dispatchers.Unconfined
        override val default: CoroutineDispatcher = Dispatchers.Unconfined
    }

    private lateinit var api: NotesApi
    private lateinit var files: FileApi

    @Before
    fun setUp() {
        server = MockWebServer().apply { start() }
        val connection = object : Connection {
            override fun baseUrl(): String? = server.url("/").toString()

            override fun apiKey(): String? = key
        }
        val client = ApiClient(OkHttpClient(), connection, dispatchers)
        api = NotesApi(client)
        files = FileApi(client)
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    private fun enqueue(code: Int, body: String, vararg headers: Pair<String, String>) {
        val response = MockResponse().setResponseCode(code).setBody(body)
        headers.forEach { (name, value) -> response.addHeader(name, value) }
        server.enqueue(response)
    }

    @Test
    fun `sends the bearer key and parses the answer`() = runTest {
        enqueue(200, Fixtures.load("agents_whoami_write"))
        val result = api.whoami()
        assertEquals("dBptRSll", result.getOrNull()?.prefix)
        val request = server.takeRequest()
        assertEquals("Bearer nmcp_abc.secret", request.getHeader("Authorization"))
        assertEquals("/api/v1/messages/peers/me", request.path)
    }

    @Test
    fun `health is called without a key`() = runTest {
        enqueue(200, """{"status":"ok"}""")
        assertEquals("ok", api.health().getOrNull()?.status)
        assertNull(server.takeRequest().getHeader("Authorization"))
    }

    @Test
    fun `find items sends paging as query parameters`() = runTest {
        enqueue(200, Fixtures.load("find_items_page1_limit5"))
        api.findItems(cursor = "abc", limit = 5, isTask = true)
        val path = server.takeRequest().path.orEmpty()
        assertTrue(path.startsWith("/api/v1/queries/find-items?"))
        assertTrue("limit=5" in path && "cursor=abc" in path && "is_task=true" in path)
    }

    @Test
    fun `project list is a get with the page in the address`() = runTest {
        enqueue(200, Fixtures.load("projects_list"))
        assertEquals(3, api.projects().getOrNull()?.projects?.size)
        val request = server.takeRequest()
        assertEquals("GET", request.method)
        assertEquals("500", request.requestUrl!!.queryParameter("limit"))
        assertEquals(null, request.requestUrl!!.queryParameter("cursor"))
    }

    @Test
    fun `401 becomes unauthorized`() = runTest {
        enqueue(401, Fixtures.load("error_401_revoked_key"))
        assertEquals(AppError.Unauthorized, api.whoami().errorOrNull())
    }

    @Test
    fun `429 plain text becomes rate limited with the header value`() = runTest {
        enqueue(429, "Too Many Requests", "Retry-After" to "21")
        assertEquals(AppError.RateLimited(21), api.today().errorOrNull())
    }

    @Test
    fun `a malformed success body becomes a bad response`() = runTest {
        enqueue(200, "not json")
        assertTrue(api.today().errorOrNull() is AppError.BadResponse)
    }

    @Test
    fun `a dropped connection becomes offline`() = runTest {
        server.enqueue(MockResponse().setSocketPolicy(SocketPolicy.DISCONNECT_AFTER_REQUEST))
        assertEquals(AppError.Offline, api.today().errorOrNull())
    }

    @Test
    fun `an answer slower than the read timeout is a server not answering, not offline`() = runTest {
        server.enqueue(MockResponse().setBody("{}").setHeadersDelay(2, TimeUnit.SECONDS))
        val seen = mutableListOf<String>()
        val observer = object : RequestObserver {
            override fun onAnswered() {
                seen += "answered"
            }

            override fun onUnreachable() {
                seen += "unreachable"
            }

            override fun onNoAnswer() {
                seen += "no answer"
            }

            override fun onServerTrouble() {
                seen += "server trouble"
            }
        }
        val connection = object : Connection {
            override fun baseUrl(): String? = server.url("/").toString()

            override fun apiKey(): String? = key
        }
        val slow = OkHttpClient.Builder().readTimeout(200, TimeUnit.MILLISECONDS).build()
        val result = NotesApi(ApiClient(slow, connection, dispatchers, observer = observer)).today()
        assertEquals(AppError.ServerNotAnswering, result.errorOrNull())
        assertEquals(listOf("no answer"), seen)
    }

    @Test
    fun `no server address fails without a request`() = runTest {
        val noServer = object : Connection {
            override fun baseUrl(): String? = null

            override fun apiKey(): String? = null
        }
        val result = NotesApi(ApiClient(OkHttpClient(), noServer, dispatchers)).today()
        assertTrue(result is AppResult.Failure)
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `the server's Date header sets the server clock`() = runTest {
        val serverTime = ServerTimeClock { Instant.parse("2026-11-24T10:00:00Z") }
        val connection = object : Connection {
            override fun baseUrl(): String? = server.url("/").toString()

            override fun apiKey(): String? = key
        }
        val timed = NotesApi(ApiClient(OkHttpClient(), connection, dispatchers, serverTime = serverTime))
        enqueue(200, """{"status":"ok"}""", "Date" to "Tue, 24 Nov 2026 12:00:00 GMT")
        timed.health()
        assertEquals(Instant.parse("2026-11-24T12:00:00Z"), serverTime.now())
    }

    @Test
    fun `an answer without a Date header leaves the phone's clock`() = runTest {
        val serverTime = ServerTimeClock { Instant.parse("2026-11-24T10:00:00Z") }
        val connection = object : Connection {
            override fun baseUrl(): String? = server.url("/").toString()

            override fun apiKey(): String? = key
        }
        val timed = NotesApi(ApiClient(OkHttpClient(), connection, dispatchers, serverTime = serverTime))
        enqueue(200, """{"status":"ok"}""")
        timed.health()
        assertEquals(Instant.parse("2026-11-24T10:00:00Z"), serverTime.now())
    }

    @Test
    fun `the API revision header of an answer reaches the watch`() = runTest {
        val watch = ApiRevisionWatch(builtFor = 1)
        val connection = object : Connection {
            override fun baseUrl(): String? = server.url("/").toString()

            override fun apiKey(): String? = key
        }
        val watched = NotesApi(ApiClient(OkHttpClient(), connection, dispatchers, apiRevision = watch))
        enqueue(404, """{"code":"route_not_found","message":"no route"}""", API_REVISION_HEADER to "2")
        watched.health()
        assertEquals(ApiMismatch.APP_IS_OLDER, watch.mismatch.value)
    }

    @Test
    fun `an attachment downloads into the target with the key only in the header`() = runTest {
        enqueue(200, "hello file")
        val target = File.createTempFile("att", ".bin").apply { delete() }
        val seen = mutableListOf<Long>()
        val result = files.downloadAttachment("a1", target, 1_000) { read, _ -> seen += read }
        assertEquals(AppResult.Success(Unit), result)
        assertEquals("hello file", target.readText())
        assertEquals(10L, seen.last())
        val request = server.takeRequest()
        assertEquals("/api/v1/attachments/a1/file", request.path)
        assertEquals("Bearer nmcp_abc.secret", request.getHeader("Authorization"))
        assertFalse(request.path.orEmpty().contains("nmcp_"))
        target.delete()
    }

    @Test
    fun `a file over the limit is refused and nothing partial is left`() = runTest {
        enqueue(200, "x".repeat(2_000))
        val target = File.createTempFile("att", ".bin").apply { delete() }
        val result = files.downloadAttachment("a1", target, 1_000) { _, _ -> }
        assertEquals(AppResult.Failure(AppError.TooLarge(1_000)), result)
        assertFalse(target.exists())
    }

    @Test
    fun `a missing attachment is an error and leaves no file`() = runTest {
        enqueue(404, """{"code":"not_found","message":"no attachment"}""")
        val target = File.createTempFile("att", ".bin").apply { delete() }
        val result = files.downloadAttachment("gone", target, 1_000) { _, _ -> }
        assertTrue(result is AppResult.Failure)
        assertFalse(target.exists())
    }

    @Test
    fun `a download sends nothing while the rate limit pause is on`() = runTest {
        val gate = RateGate(app.notesmcp.android.core.time.SystemAppClock).apply { pause(60) }
        val connection = object : Connection {
            override fun baseUrl(): String? = server.url("/").toString()

            override fun apiKey(): String? = key
        }
        val paused = FileApi(ApiClient(OkHttpClient(), connection, dispatchers, gate))
        server.enqueue(MockResponse().setBody("x"))
        val target = File.createTempFile("download", ".bin")
        val result = paused.downloadRemoteImage("https://example.com/a.png", target, 1024)
        assertTrue((result as AppResult.Failure).error is AppError.RateLimited)
        assertEquals(0, server.requestCount)
        target.delete()
    }

    @Test
    fun `a create answered 201 parses like a 200`() = runTest {
        enqueue(201, Fixtures.load("item_create"), "Location" to "/api/v1/items/x")
        val result = api.createItem(CreateItemRequestDto(title = "Pay rent", isTask = true, idempotencyKey = "k1"))
        assertTrue(result is AppResult.Success)
    }

    @Test
    fun `a delete answered 204 with no body is a success`() = runTest {
        server.enqueue(MockResponse().setResponseCode(204))
        assertEquals(AppResult.Success(Unit), api.savedViewEdits.delete("v1"))
        assertEquals("DELETE", server.takeRequest().method)
    }

    @Test
    fun `a 409 read_only write is a read-only item`() = runTest {
        enqueue(409, Fixtures.load("error_409_read_only"))
        val result = api.deleteAttachment("a1")
        assertEquals(AppError.ReadOnlyItem, (result as AppResult.Failure).error)
    }
}
