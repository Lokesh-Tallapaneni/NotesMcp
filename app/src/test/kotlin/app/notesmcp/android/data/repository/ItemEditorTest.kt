package app.notesmcp.android.data.repository

import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.errorOrNull
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Connection
import app.notesmcp.android.data.remote.Fixtures
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.model.Priority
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

class ItemEditorTest {
    private lateinit var server: MockWebServer
    private var canWrite = true
    private var online = true
    private val refreshed = mutableListOf<Pair<String, ItemAction>>()
    private lateinit var editor: ItemEditor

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
        editor = DefaultItemEditor(
            api = NotesApi(ApiClient(OkHttpClient(), connection, dispatchers)),
            canWrite = { canWrite },
            isOnline = { online },
            afterWrite = { id, action -> refreshed += id to action }
        )
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    private fun reply(code: Int, body: String) = server.enqueue(MockResponse().setResponseCode(code).setBody(body))

    @Test
    fun `completing sends no force flag and then refreshes what shows the item`() = runTest {
        reply(200, Fixtures.load("item_done"))
        val result = editor.perform("item1", ItemAction.Complete())
        assertEquals(AppResult.Success(Unit), result)
        val request = server.takeRequest()
        assertEquals("/api/v1/items/item1/done", request.path)
        assertEquals("{}", request.body.readUtf8())
        assertEquals(listOf("item1" to ItemAction.Complete()), refreshed)
    }

    @Test
    fun `an edit carries the version it was read at so a stale one is refused`() = runTest {
        reply(409, Fixtures.load("error_409_stale_edit"))
        val result = editor.perform("item1", ItemAction.Rename(" New title ", "2026-11-13T18:38:27+00:00"))
        assertTrue(result.errorOrNull() is AppError.Conflict)
        val request = server.takeRequest()
        assertEquals("PATCH", request.method)
        assertEquals(
            """{"title":"New title","expected_updated_at":"2026-11-13T18:38:27+00:00"}""",
            request.body.readUtf8()
        )
        assertTrue("a refused edit changes nothing, so nothing is re-read", refreshed.isEmpty())
    }

    @Test
    fun `completing something that waits on others reports how many`() = runTest {
        reply(409, Fixtures.load("error_409_blocked_by_dependencies"))
        assertEquals(AppError.Blocked(1), editor.perform("item1", ItemAction.Complete()).errorOrNull())
        reply(200, Fixtures.load("item_done"))
        assertEquals(AppResult.Success(Unit), editor.perform("item1", ItemAction.Complete(force = true)))
        server.takeRequest()
        assertEquals("""{"force":true}""", server.takeRequest().body.readUtf8())
    }

    @Test
    fun `offline nothing is sent`() = runTest {
        online = false
        val error = editor.perform("item1", ItemAction.Archive).errorOrNull()
        assertEquals(AppError.NotAllowed(AppError.NotAllowed.Reason.OFFLINE), error)
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `a key that cannot write sends nothing`() = runTest {
        canWrite = false
        val error = editor.perform("item1", ItemAction.Pin).errorOrNull()
        assertEquals(AppError.NotAllowed(AppError.NotAllowed.Reason.READ_ONLY_KEY), error)
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `an item that was never sent is not edited through the server`() = runTest {
        val error = editor.perform("local:abc", ItemAction.Archive).errorOrNull()
        assertEquals(AppError.NotAllowed(AppError.NotAllowed.Reason.PENDING_ITEM), error)
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `a blank title or comment is refused before the request`() = runTest {
        assertTrue(editor.perform("item1", ItemAction.Rename("  ", null)).errorOrNull() is AppError.Validation)
        assertTrue(editor.perform("item1", ItemAction.Comment("")).errorOrNull() is AppError.Validation)
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `priority is sent as the lower case level the server knows`() = runTest {
        reply(200, Fixtures.load("item_priority"))
        assertEquals(AppResult.Success(Unit), editor.perform("item1", ItemAction.SetPriority(Priority.HIGH)))
        val request = server.takeRequest()
        assertEquals("/api/v1/items/item1/priority", request.path)
        assertEquals("""{"level":"high"}""", request.body.readUtf8())
    }

    @Test
    fun `clearing the due date sends clear_due and a read only comment maps cleanly`() = runTest {
        reply(200, Fixtures.load("item_patch_due"))
        editor.perform("item1", ItemAction.ClearDue)
        assertEquals("""{"clear_due":true}""", server.takeRequest().body.readUtf8())
        reply(400, Fixtures.load("error_400_read_only_comment"))
        assertEquals(AppError.ReadOnlyItem, editor.perform("item1", ItemAction.Comment("hi")).errorOrNull())
    }
}
