package app.notesmcp.android.data.repository

import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.errorOrNull
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Connection
import app.notesmcp.android.data.remote.Fixtures
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.data.remote.PeopleApi
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.edit.MAX_ATTACHMENT_BYTES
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
    private val queued = mutableListOf<Pair<String, ItemAction>>()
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
        val client = ApiClient(OkHttpClient(), connection, dispatchers)
        editor = DefaultItemEditor(
            api = NotesApi(client),
            people = PeopleApi(client),
            canWrite = { canWrite },
            isOnline = { online },
            afterWrite = { id, action -> refreshed += id to action },
            queue = { id, action ->
                queued += id to action
                AppResult.Success(Unit)
            }
        )
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    private fun reply(code: Int, body: String) = server.enqueue(MockResponse().setResponseCode(code).setBody(body))

    @Test
    fun `a change for later is queued even online and never waits on the server`() = runTest {
        assertEquals(AppResult.Success(Unit), editor.performLater("item1", ItemAction.Complete()))
        assertEquals(listOf("item1" to ItemAction.Complete()), queued)
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `a change for later is still refused for a read only key`() = runTest {
        canWrite = false
        assertTrue(editor.performLater("item1", ItemAction.Complete()) is AppResult.Failure)
        assertTrue(queued.isEmpty())
    }

    @Test
    fun `completing is one edit that sets done and then refreshes what shows the item`() = runTest {
        reply(200, Fixtures.load("item_done"))
        val result = editor.perform("item1", ItemAction.Complete())
        assertEquals(AppResult.Success(Unit), result)
        val request = server.takeRequest()
        assertEquals("PATCH", request.method)
        assertEquals("/api/v1/items/item1", request.path)
        assertEquals("""{"done":true}""", request.body.readUtf8())
        assertEquals(listOf("item1" to ItemAction.Complete()), refreshed)
    }

    @Test
    fun `archiving and restoring are each one edit of the same item`() = runTest {
        listOf(ItemAction.Archive to """{"archived":true}""", ItemAction.Restore to """{"archived":false}""")
            .forEach { (action, body) ->
                reply(200, Fixtures.load("item_done"))
                editor.perform("item1", action)
                val request = server.takeRequest()
                assertEquals("PATCH /api/v1/items/item1", "${request.method} ${request.path}")
                assertEquals(body, request.body.readUtf8())
            }
    }

    @Test
    fun `completing anyway carries the force flag`() = runTest {
        reply(200, Fixtures.load("item_done"))
        editor.perform("item1", ItemAction.Complete(force = true))
        assertEquals("""{"done":true,"force":true}""", server.takeRequest().body.readUtf8())
    }

    @Test
    fun `reopening, snoozing and waking are each one edit of the same item`() = runTest {
        val sent = listOf(
            ItemAction.Reopen to """{"done":false}""",
            ItemAction.Snooze("2026-11-20T09:00:00+00:00") to """{"snoozed_until":"2026-11-20T09:00:00+00:00"}""",
            ItemAction.Unsnooze to """{"snoozed_until":null}"""
        )
        sent.forEach { (action, body) ->
            reply(200, Fixtures.load("item_done"))
            editor.perform("item1", action)
            val request = server.takeRequest()
            assertEquals("PATCH /api/v1/items/item1", "${request.method} ${request.path}")
            assertEquals(body, request.body.readUtf8())
        }
    }

    @Test
    fun `an edit carries the version it was read at so a stale one is refused and the latest is read`() = runTest {
        reply(409, Fixtures.load("error_409_stale_edit"))
        val result = editor.perform("item1", ItemAction.Rename(" New title ", "2026-11-13T18:38:27+00:00"))
        assertTrue(result.errorOrNull() is AppError.Conflict)
        val request = server.takeRequest()
        assertEquals("PATCH", request.method)
        assertEquals(
            """{"title":"New title","expected_updated_at":"2026-11-13T18:38:27+00:00"}""",
            request.body.readUtf8()
        )
        // The saved copy is older than the server's, so it is read again and the page shows the latest version.
        assertEquals(listOf("item1" to ItemAction.Rename(" New title ", "2026-11-13T18:38:27+00:00")), refreshed)
    }

    @Test
    fun `an edit to an item deleted elsewhere reads it again so the page shows it is gone`() = runTest {
        reply(404, Fixtures.load("error_404_item"))
        val action = ItemAction.Rename("New title", "v1")
        assertEquals(AppError.NotFound, editor.perform("item1", action).errorOrNull())
        assertEquals(listOf("item1" to action), refreshed)
    }

    @Test
    fun `a title and body edited together go out as one request carrying both`() = runTest {
        reply(200, Fixtures.load("item_done"))
        val result = editor.perform("item1", ItemAction.EditTitleAndBody(" New title ", "New body", "v1"))
        assertEquals(AppResult.Success(Unit), result)
        val request = server.takeRequest()
        assertEquals("PATCH", request.method)
        assertEquals(
            """{"title":"New title","body":"New body","expected_updated_at":"v1"}""",
            request.body.readUtf8()
        )
        assertEquals(1, server.requestCount)
    }

    @Test
    fun `a combined edit with a blank title is refused before any request`() = runTest {
        val error = editor.perform("item1", ItemAction.EditTitleAndBody("  ", "New body", "v1")).errorOrNull()
        assertTrue(error is AppError.Validation)
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `completing something that waits on others reports how many`() = runTest {
        reply(409, Fixtures.load("error_409_blocked_by_dependencies"))
        assertEquals(AppError.Blocked(1), editor.perform("item1", ItemAction.Complete()).errorOrNull())
        reply(200, Fixtures.load("item_done"))
        assertEquals(AppResult.Success(Unit), editor.perform("item1", ItemAction.Complete(force = true)))
        server.takeRequest()
        assertEquals("""{"done":true,"force":true}""", server.takeRequest().body.readUtf8())
    }

    @Test
    fun `offline nothing is sent`() = runTest {
        online = false
        val error = editor.perform("item1", ItemAction.Archive).errorOrNull()
        assertEquals(AppError.NotAllowed(AppError.NotAllowed.Reason.OFFLINE), error)
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `offline complete reopen snooze unsnooze and due changes are queued, not sent`() = runTest {
        online = false
        val actions = listOf(
            ItemAction.Complete(),
            ItemAction.Reopen,
            ItemAction.Snooze("2026-11-20T09:00:00+00:00"),
            ItemAction.Unsnooze,
            ItemAction.SetDue("2026-11-21T09:00:00+00:00"),
            ItemAction.ClearDue
        )
        actions.forEach { assertEquals(AppResult.Success(Unit), editor.perform("item1", it)) }
        assertEquals(actions.map { "item1" to it }, queued)
        assertEquals(0, server.requestCount)
        assertTrue("a queued change is not a refresh of the lists", refreshed.isEmpty())
    }

    @Test
    fun `offline a forced completion is refused because only the server knows what it waits on`() = runTest {
        online = false
        val error = editor.perform("item1", ItemAction.Complete(force = true)).errorOrNull()
        assertEquals(AppError.NotAllowed(AppError.NotAllowed.Reason.OFFLINE), error)
        assertTrue(queued.isEmpty())
    }

    @Test
    fun `offline an edit that is not queueable is still refused`() = runTest {
        online = false
        listOf(ItemAction.Pin, ItemAction.Restore, ItemAction.Rename("x", "t")).forEach {
            assertEquals(
                AppError.NotAllowed(AppError.NotAllowed.Reason.OFFLINE),
                editor.perform("item1", it).errorOrNull()
            )
        }
        assertTrue(queued.isEmpty())
    }

    @Test
    fun `offline a key that cannot write queues nothing`() = runTest {
        online = false
        canWrite = false
        assertEquals(
            AppError.NotAllowed(AppError.NotAllowed.Reason.READ_ONLY_KEY),
            editor.perform("item1", ItemAction.Complete()).errorOrNull()
        )
        assertTrue(queued.isEmpty())
    }

    @Test
    fun `online a change is sent at once and never queued`() = runTest {
        reply(200, Fixtures.load("item_done"))
        editor.perform("item1", ItemAction.Complete())
        assertTrue(queued.isEmpty())
        assertEquals(1, server.requestCount)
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
    fun `priority is sent as the lower case level in the item edit`() = runTest {
        reply(200, Fixtures.load("item_done"))
        assertEquals(AppResult.Success(Unit), editor.perform("item1", ItemAction.SetPriority(Priority.HIGH)))
        val request = server.takeRequest()
        assertEquals("PATCH", request.method)
        assertEquals("/api/v1/items/item1", request.path)
        assertEquals("""{"priority":"high"}""", request.body.readUtf8())
    }

    @Test
    fun `a repeat is sent as the phrase and a plan as a day and an evening flag in the item edit`() = runTest {
        reply(200, Fixtures.load("item_done"))
        assertEquals(AppResult.Success(Unit), editor.perform("item1", ItemAction.SetRepeat("weekly")))
        val repeat = server.takeRequest()
        assertEquals("PATCH", repeat.method)
        assertEquals("/api/v1/items/item1", repeat.path)
        assertEquals("""{"repeat":"weekly"}""", repeat.body.readUtf8())
        reply(200, Fixtures.load("item_done"))
        assertEquals(AppResult.Success(Unit), editor.perform("item1", ItemAction.SetPlan("today", evening = true)))
        val plan = server.takeRequest()
        assertEquals("PATCH", plan.method)
        assertEquals("/api/v1/items/item1", plan.path)
        assertEquals("""{"plan":"today","plan_evening":true}""", plan.body.readUtf8())
        reply(200, Fixtures.load("item_done"))
        assertEquals(AppResult.Success(Unit), editor.perform("item1", ItemAction.SetPlan(null)))
        assertEquals("""{"plan":null}""", server.takeRequest().body.readUtf8())
        reply(200, Fixtures.load("item_done"))
        assertEquals(AppResult.Success(Unit), editor.perform("item1", ItemAction.SetRepeat(null)))
        assertEquals("""{"repeat":null}""", server.takeRequest().body.readUtf8())
    }

    @Test
    fun `pin and unpin are the pinned field of the item edit`() = runTest {
        reply(200, Fixtures.load("item_done"))
        reply(200, Fixtures.load("item_done"))
        assertEquals(AppResult.Success(Unit), editor.perform("item1", ItemAction.Pin))
        assertEquals(AppResult.Success(Unit), editor.perform("item1", ItemAction.Unpin))
        val pin = server.takeRequest()
        assertEquals("PATCH", pin.method)
        assertEquals("/api/v1/items/item1", pin.path)
        assertEquals("""{"pinned":true}""", pin.body.readUtf8())
        assertEquals("""{"pinned":false}""", server.takeRequest().body.readUtf8())
    }

    @Test
    fun `a repeat the server refuses for a synced task comes back as an error and nothing is changed`() = runTest {
        reply(422, """{"detail":"repeating is available for local tasks; this one lives in todoist"}""")
        val result = editor.perform("item1", ItemAction.SetRepeat("daily"))
        assertTrue(result is AppResult.Failure)
    }

    @Test
    fun `clearing the due date sends a null due and a read only edit maps cleanly`() = runTest {
        reply(200, Fixtures.load("item_patch_due"))
        editor.perform("item1", ItemAction.ClearDue)
        assertEquals("""{"due":null}""", server.takeRequest().body.readUtf8())
        reply(409, Fixtures.load("error_409_read_only"))
        assertEquals(AppError.ReadOnlyItem, editor.perform("item1", ItemAction.EditBody("new", null)).errorOrNull())
    }

    @Test
    fun `a kept comment is edited deleted and restored on its own item`() = runTest {
        reply(200, "{}")
        reply(204, "")
        reply(200, "{}")
        assertEquals(
            AppResult.Success(Unit),
            editor.perform("item1", ItemAction.EditComment("c1", " Paid all ", "Paid"))
        )
        assertEquals(AppResult.Success(Unit), editor.perform("item1", ItemAction.DeleteComment("c1")))
        assertEquals(AppResult.Success(Unit), editor.perform("item1", ItemAction.RestoreComment("c1")))
        val edit = server.takeRequest()
        assertEquals("PATCH /api/v1/items/item1/comments/c1", "${edit.method} ${edit.path}")
        assertEquals("""{"body":"Paid all"}""", edit.body.readUtf8())
        assertEquals("DELETE /api/v1/items/item1/comments/c1", server.takeRequest().let { "${it.method} ${it.path}" })
        assertEquals(
            "POST /api/v1/items/item1/comments/c1/restore",
            server.takeRequest().let { "${it.method} ${it.path}" }
        )
    }

    @Test
    fun `a new comment is posted to comments naming its item`() = runTest {
        reply(201, "{}")
        assertEquals(AppResult.Success(Unit), editor.perform("item1", ItemAction.Comment("Paid", "k1")))
        val post = server.takeRequest()
        assertEquals("POST /api/v1/comments", "${post.method} ${post.path}")
        assertEquals("""{"item_id":"item1","body":"Paid","idempotency_key":"k1"}""", post.body.readUtf8())
    }

    @Test
    fun `an emptied comment is refused before it is sent`() = runTest {
        val result = editor.perform("item1", ItemAction.EditComment("c1", "  ", "Paid"))
        assertEquals(AppError.Validation("body", "must not be empty"), result.errorOrNull())
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `a link goes from this item to the chosen one and a dependency makes this item wait`() = runTest {
        reply(201, Fixtures.load("links_add"))
        reply(201, """{"from_item_id":"blocker","from_record_id":null,"to_item_id":"me","link_type":"blocks"}""")
        assertEquals(AppResult.Success(Unit), editor.perform("me", ItemAction.AddLink("other")))
        assertEquals(AppResult.Success(Unit), editor.perform("me", ItemAction.AddWaitsOn("blocker")))
        val link = server.takeRequest()
        assertEquals("POST /api/v1/links", "${link.method} ${link.path}")
        assertEquals(
            """{"from_item_id":"me","to_item_id":"other","link_type":"references"}""",
            link.body.readUtf8()
        )
        val dependency = server.takeRequest()
        // A dependency is a link of type blocks: the blocker must be done first.
        assertEquals("POST /api/v1/links", "${dependency.method} ${dependency.path}")
        assertEquals(
            """{"from_item_id":"blocker","to_item_id":"me","link_type":"blocks"}""",
            dependency.body.readUtf8()
        )
    }

    @Test
    fun `removing a link or a dependency deletes it`() = runTest {
        reply(204, "")
        reply(204, "")
        assertEquals(AppResult.Success(Unit), editor.perform("me", ItemAction.RemoveLink("other")))
        assertEquals(AppResult.Success(Unit), editor.perform("me", ItemAction.RemoveWaitsOn("blocker")))
        val link = server.takeRequest()
        assertEquals(
            "DELETE /api/v1/links?from_item_id=me&to_item_id=other&link_type=references",
            "${link.method} ${link.path}"
        )
        val dependency = server.takeRequest()
        assertEquals(
            "DELETE /api/v1/links?from_item_id=blocker&to_item_id=me&link_type=blocks",
            "${dependency.method} ${dependency.path}"
        )
    }

    @Test
    fun `removing a link sends the link's own type so a link of another type is really removed`() = runTest {
        reply(204, "")
        reply(204, "")
        editor.perform("me", ItemAction.RemoveLink("other", "mentions"))
        editor.perform("me", ItemAction.RemoveLink("other"))
        assertEquals("/api/v1/links?from_item_id=me&to_item_id=other&link_type=mentions", server.takeRequest().path)
        assertEquals("/api/v1/links?from_item_id=me&to_item_id=other&link_type=references", server.takeRequest().path)
    }

    @Test
    fun `a cycle is reported and linking an item to itself is refused before any request`() = runTest {
        reply(409, Fixtures.load("error_409_cycle"))
        assertEquals(AppError.Cycle, editor.perform("me", ItemAction.AddWaitsOn("blocker")).errorOrNull())
        assertTrue(editor.perform("me", ItemAction.AddLink("me")).errorOrNull() is AppError.Validation)
        assertTrue(editor.perform("me", ItemAction.AddWaitsOn("me")).errorOrNull() is AppError.Validation)
        assertEquals(1, server.requestCount)
    }

    @Test
    fun `ticking a body checkbox sends the line and the new state and a bad line is a validation error`() = runTest {
        reply(200, Fixtures.load("item_done"))
        assertEquals(
            AppResult.Success(Unit),
            editor.perform("n1", ItemAction.TickBodyTask(4, true, "2026-12-18T09:00:00+00:00"))
        )
        val request = server.takeRequest()
        assertEquals("/api/v1/items/n1/body/task", request.path)
        assertEquals(
            """{"line":4,"checked":true,"expected_updated_at":"2026-12-18T09:00:00+00:00"}""",
            request.body.readUtf8()
        )
        reply(422, Fixtures.load("error_422_validation"))
        assertTrue(
            editor.perform(
                "n1",
                ItemAction.TickBodyTask(99, false, "2026-12-18T09:00:00+00:00")
            ).errorOrNull() is AppError.Validation
        )
    }

    @Test
    fun `moving sends the project id or a null project and tags are added or removed with a patch`() = runTest {
        repeat(4) { reply(200, Fixtures.load("item_patch_due")) }
        editor.perform("me", ItemAction.MoveToProject("p1"))
        editor.perform("me", ItemAction.MoveToProject(null))
        editor.perform("me", ItemAction.AddTag(" #Ops "))
        editor.perform("me", ItemAction.RemoveTag("old"))
        assertEquals("""{"project_id":"p1"}""", server.takeRequest().body.readUtf8())
        assertEquals("""{"project_id":null}""", server.takeRequest().body.readUtf8())
        assertEquals("""{"add_tags":["Ops"]}""", server.takeRequest().body.readUtf8())
        assertEquals("""{"remove_tags":["old"]}""", server.takeRequest().body.readUtf8())
        assertTrue(editor.perform("me", ItemAction.AddTag(" # ")).errorOrNull() is AppError.Validation)
    }

    @Test
    fun `an attachment is sent as base64 under its name and deleting one uses its id`() = runTest {
        reply(200, Fixtures.load("item_attachments_text"))
        reply(200, "{\"ok\": true}")
        val file = ItemAction.AddAttachment("note.txt", "hi".toByteArray(), "k1")
        assertEquals(AppResult.Success(Unit), editor.perform("me", file))
        assertEquals(AppResult.Success(Unit), editor.perform("me", ItemAction.DeleteAttachment("att1")))
        val upload = server.takeRequest()
        assertEquals("/api/v1/items/me/attachments", upload.path)
        val sent = """{"file_name":"note.txt","content_base64":"aGk=","idempotency_key":"k1"}"""
        assertEquals(sent, upload.body.readUtf8())
        val delete = server.takeRequest()
        assertEquals("DELETE", delete.method)
        assertEquals("/api/v1/attachments/att1", delete.path)
    }

    @Test
    fun `a file over 5 MB or without a name is refused before any request`() = runTest {
        val big = ItemAction.AddAttachment("big.bin", ByteArray(MAX_ATTACHMENT_BYTES + 1))
        assertTrue(editor.perform("me", big).errorOrNull() is AppError.Validation)
        assertTrue(
            editor.perform("me", ItemAction.AddAttachment(" ", ByteArray(1))).errorOrNull() is AppError.Validation
        )
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `an assignee is sent trimmed and a blank one clears`() = runTest {
        server.enqueue(MockResponse().setResponseCode(200).setBody("{}"))
        server.enqueue(MockResponse().setResponseCode(200).setBody("{}"))
        editor.perform("i1", ItemAction.SetAssignee("  Sam  "))
        val first = server.takeRequest()
        assertEquals("PATCH", first.method)
        assertEquals("/api/v1/items/i1", first.path)
        assertEquals("""{"assignee":"Sam"}""", first.body.readUtf8())
        editor.perform("i1", ItemAction.SetAssignee(" "))
        assertEquals("""{"assignee":null}""", server.takeRequest().body.readUtf8())
    }
}
