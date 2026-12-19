package app.notesmcp.android.data.repository

import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.BulkApi
import app.notesmcp.android.data.remote.Connection
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.model.Priority
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.delay
import kotlinx.coroutines.test.currentTime
import kotlinx.coroutines.test.runTest
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class BatchEditorTest {
    private inner class FakeEditor(private val failing: Map<String, AppError> = emptyMap()) : ItemEditor {
        val seen = mutableListOf<String>()

        override fun canSendNow(): Boolean = sendNow
        val refreshFlags = mutableListOf<Boolean>()
        var inFlight = 0
        var peak = 0

        override suspend fun perform(itemId: String, action: ItemAction, refreshAfter: Boolean): AppResult<Unit> {
            seen += itemId
            refreshFlags += refreshAfter
            inFlight++
            peak = maxOf(peak, inFlight)
            delay(10)
            inFlight--
            return failing[itemId]?.let { AppResult.Failure(it) } ?: AppResult.Success(Unit)
        }
    }

    private var refreshes = 0
    private var sendNow = false
    private lateinit var server: MockWebServer
    private lateinit var bulk: BulkApi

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
        bulk = BulkApi(ApiClient(OkHttpClient(), connection, dispatchers))
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    private fun batch(editor: ItemEditor) = DefaultBatchEditor(editor, bulk) { refreshes++ }

    private fun answer(vararg results: String) = server.enqueue(
        MockResponse().setBody(
            """{"matched":${results.size},"applied":0,"skipped":0,"duration_ms":1,"results":[${results.joinToString(
                ","
            )}]}"""
        )
    )

    @Test
    fun `every item gets its own call and the lists are re-read once`() = runTest {
        val editor = FakeEditor()
        val result = batch(editor).perform(listOf("a", "b", "c"), ItemAction.Archive)
        assertEquals(3, result.succeeded)
        assertTrue(result.failures.isEmpty())
        assertEquals(setOf("a", "b", "c"), editor.seen.toSet())
        assertEquals(listOf(false, false, false), editor.refreshFlags)
        assertEquals(1, refreshes)
    }

    @Test
    fun `no more than four calls are in flight at once`() = runTest {
        val editor = FakeEditor()
        batch(editor).perform((1..20).map { "item$it" }, ItemAction.Archive)
        assertEquals(4, editor.peak)
        assertTrue("20 calls of 10 ms in groups of 4 take 50 ms", currentTime >= 50)
    }

    @Test
    fun `failures are reported per item and the rest still go through`() = runTest {
        val editor = FakeEditor(mapOf("b" to AppError.Blocked(2), "d" to AppError.NotFound))
        val result = batch(editor).perform(listOf("a", "b", "c", "d"), ItemAction.Complete())
        assertEquals(2, result.succeeded)
        assertEquals(2, result.failed)
        assertEquals(AppError.Blocked(2), result.failures["b"])
        assertEquals(AppError.NotFound, result.failures["d"])
        assertEquals(1, refreshes)
    }

    @Test
    fun `when nothing changed nothing is re-read`() = runTest {
        val editor = FakeEditor(mapOf("a" to AppError.NotFound))
        batch(editor).perform(listOf("a"), ItemAction.Archive)
        assertEquals(0, refreshes)
    }

    @Test
    fun `a repeated id is sent once`() = runTest {
        val editor = FakeEditor()
        val result = batch(editor).perform(listOf("a", "a", "b"), ItemAction.Pin)
        assertEquals(2, result.succeeded)
        assertEquals(2, editor.seen.size)
    }

    @Test
    fun `online an action with a bulk form is one call for every item`() = runTest {
        sendNow = true
        val editor = FakeEditor()
        answer(
            """{"id":"a","source":"local","ok":true,"previous":{"archived":false}}""",
            """{"id":"b","source":"github","ok":false,"error":{"code":"read_only","message":"GitHub is read only"}}"""
        )
        val result = batch(editor).perform(listOf("a", "b", "a"), ItemAction.Archive)
        val request = server.takeRequest()
        assertEquals("POST /api/v1/items/bulk", "${request.method} ${request.path}")
        assertEquals("""{"action":"archive","ids":["a","b"]}""", request.body.readUtf8())
        assertTrue(editor.seen.isEmpty())
        assertEquals(1, result.succeeded)
        assertEquals(mapOf("b" to AppError.ReadOnlyItem), result.failures)
        assertEquals(1, refreshes)
    }

    @Test
    fun `the bulk form carries what the action needs, and null clears`() = runTest {
        sendNow = true
        val sent = listOf(
            ItemAction.ClearDue to """{"action":"set_due","ids":["a"],"due":null}""",
            ItemAction.MoveToProject(null) to """{"action":"move","ids":["a"],"project_id":null}""",
            ItemAction.AddTag(" #Ops ") to """{"action":"tag","ids":["a"],"add_tags":["Ops"]}""",
            ItemAction.Pin to """{"action":"pin","ids":["a"]}""",
            ItemAction.SetPriority(Priority.HIGH) to """{"action":"set_priority","ids":["a"],"priority":"high"}""",
            ItemAction.SetPriority(null) to """{"action":"set_priority","ids":["a"],"priority":null}""",
            ItemAction.SetPlan(null) to """{"action":"plan","ids":["a"],"plan":null,"plan_evening":false}""",
            ItemAction.Unsnooze to """{"action":"wake","ids":["a"]}"""
        )
        sent.forEach { (action, body) ->
            answer("""{"id":"a","source":"local","ok":true}""")
            batch(FakeEditor()).perform(listOf("a"), action)
            assertEquals(body, server.takeRequest().body.readUtf8())
        }
    }

    @Test
    fun `offline or without a bulk form each item is its own call`() = runTest {
        val offline = FakeEditor()
        batch(offline).perform(listOf("a", "b"), ItemAction.Archive)
        assertEquals(setOf("a", "b"), offline.seen.toSet())
        sendNow = true
        val repeating = FakeEditor()
        batch(repeating).perform(listOf("a", "b"), ItemAction.SetRepeat("daily"))
        assertEquals(setOf("a", "b"), repeating.seen.toSet())
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `a bulk call that fails as a whole fails every item and re-reads nothing`() = runTest {
        sendNow = true
        server.enqueue(MockResponse().setResponseCode(500).setBody("{}"))
        val result = batch(FakeEditor()).perform(listOf("a", "b"), ItemAction.Complete())
        assertEquals(0, result.succeeded)
        assertEquals(setOf("a", "b"), result.failures.keys)
        assertEquals(0, refreshes)
    }
}
