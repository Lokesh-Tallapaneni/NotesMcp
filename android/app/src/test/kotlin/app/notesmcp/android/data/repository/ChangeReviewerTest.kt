package app.notesmcp.android.data.repository

import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.errorOrNull
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Connection
import app.notesmcp.android.data.remote.Fixtures
import app.notesmcp.android.data.remote.NotesApi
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

class ChangeReviewerTest {
    private lateinit var server: MockWebServer
    private var canWrite = true
    private var online = true
    private val refreshes = mutableListOf<Boolean>()
    private lateinit var reviewer: ChangeReviewer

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
        reviewer = DefaultChangeReviewer(
            api = NotesApi(ApiClient(OkHttpClient(), connection, dispatchers)),
            canWrite = { canWrite },
            isOnline = { online },
            afterReview = { reverted -> refreshes += reverted }
        )
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    private fun reply(code: Int, body: String = "{\"ok\":true}") =
        server.enqueue(MockResponse().setResponseCode(code).setBody(body))

    @Test
    fun `putting a change back posts to restore and refreshes the item lists`() = runTest {
        reply(200)
        assertEquals(AppResult.Success(Unit), reviewer.restore(73, kept = false))
        val request = server.takeRequest()
        assertEquals("/api/v1/changes/73/restore", request.path)
        assertEquals("{\"was\":\"reverted\"}", request.body.readUtf8())
        assertEquals(listOf(true), refreshes)
    }

    @Test
    fun `reopening a kept change names the keep and leaves the item lists alone`() = runTest {
        reply(200)
        assertEquals(AppResult.Success(Unit), reviewer.restore(73, kept = true))
        assertEquals("{\"was\":\"accepted\"}", server.takeRequest().body.readUtf8())
        assertEquals(listOf(false), refreshes)
    }

    @Test
    fun `accepting posts to the change and does not ask for the item lists`() = runTest {
        reply(200)
        assertEquals(AppResult.Success(Unit), reviewer.accept(73))
        val request = server.takeRequest()
        assertEquals("POST", request.method)
        assertEquals("/api/v1/changes/73/accept", request.path)
        assertEquals(listOf(false), refreshes)
    }

    @Test
    fun `reverting posts to revert and asks for the item lists to be re-read`() = runTest {
        reply(200)
        assertEquals(AppResult.Success(Unit), reviewer.revert(72))
        assertEquals("/api/v1/changes/72/revert", server.takeRequest().path)
        assertEquals(listOf(true), refreshes)
    }

    @Test
    fun `accept all posts once, up to the newest change shown`() = runTest {
        reply(200)
        assertEquals(AppResult.Success(Unit), reviewer.acceptAll(42))
        val request = server.takeRequest()
        assertEquals("/api/v1/changes/accept-all", request.path)
        assertEquals("""{"up_to_id":42}""", request.body.readUtf8())
    }

    @Test
    fun `a change someone else already reviewed still refreshes the list`() = runTest {
        reply(409, Fixtures.load("error_409_conflict_already_reviewed"))
        assertTrue(reviewer.accept(73).errorOrNull() is AppError.Conflict)
        assertEquals(listOf(false), refreshes)
    }

    @Test
    fun `a change that no longer exists is reported and does not refresh`() = runTest {
        reply(404, Fixtures.load("error_404_change"))
        assertEquals(AppError.NotFound, reviewer.revert(999).errorOrNull())
        assertTrue(refreshes.isEmpty())
    }

    @Test
    fun `a key that cannot write or no connection sends nothing`() = runTest {
        canWrite = false
        assertEquals(
            AppError.NotAllowed(AppError.NotAllowed.Reason.READ_ONLY_KEY),
            reviewer.acceptAll(1).errorOrNull()
        )
        canWrite = true
        online = false
        assertEquals(AppError.NotAllowed(AppError.NotAllowed.Reason.OFFLINE), reviewer.accept(1).errorOrNull())
        assertEquals(0, server.requestCount)
    }
}
