package app.notesmcp.android.data.repository

import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.errorOrNull
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Connection
import app.notesmcp.android.data.remote.Fixtures
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.data.remote.ProjectsApi
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.edit.CatalogDone
import app.notesmcp.android.domain.edit.undo
import app.notesmcp.android.domain.model.AgentMainAction
import app.notesmcp.android.domain.task.TaskGroup
import app.notesmcp.android.domain.task.TaskOrder
import app.notesmcp.android.domain.task.TaskQuery
import app.notesmcp.android.domain.task.TaskTab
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

class CatalogEditorTest {
    private lateinit var server: MockWebServer
    private var canWrite = true
    private var online = true
    private var admin = true
    private val refreshed = mutableListOf<CatalogAction>()
    private lateinit var editor: CatalogEditor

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
        editor = DefaultCatalogEditor(
            api = NotesApi(client),
            projects = ProjectsApi(client),
            canWrite = { canWrite },
            isOnline = { online },
            afterWrite = { refreshed += it },
            canAdmin = { admin }
        )
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    private fun reply(code: Int, body: String) = server.enqueue(MockResponse().setResponseCode(code).setBody(body))

    @Test
    fun `renaming a project patches it with the trimmed name then refreshes`() = runTest {
        reply(200, Fixtures.load("project_get"))
        val action = CatalogAction.RenameProject("p1", " New name ")
        assertEquals(AppResult.Success(CatalogDone.DONE), editor.perform(action))
        val request = server.takeRequest()
        assertEquals("PATCH", request.method)
        assertEquals("/api/v1/projects/p1", request.path)
        assertEquals("""{"name":"New name"}""", request.body.readUtf8())
        assertEquals(listOf<CatalogAction>(action), refreshed)
    }

    @Test
    fun `a sub-project is created with its parent`() = runTest {
        reply(200, Fixtures.load("project_get"))
        editor.perform(CatalogAction.CreateProject("Refunds", idempotencyKey = "k1", parentId = "p1"))
        val body = server.takeRequest().body.readUtf8()
        assertTrue(body, body.contains("\"parent_id\":\"p1\""))
    }

    @Test
    fun `moving to the top level sends a null parent`() = runTest {
        reply(200, Fixtures.load("project_get"))
        editor.perform(CatalogAction.MoveProject("p2", null))
        val request = server.takeRequest()
        assertEquals("PATCH", request.method)
        assertEquals("/api/v1/projects/p2", request.path)
        assertEquals("""{"parent_id":null}""", request.body.readUtf8())
    }

    @Test
    fun `a project name over 200 characters or a self parent is refused before sending`() = runTest {
        val long = editor.perform(CatalogAction.CreateProject("x".repeat(201)))
        assertTrue(long is AppResult.Failure && long.error is AppError.Validation)
        val rename = editor.perform(CatalogAction.RenameProject("p1", "y".repeat(201)))
        assertTrue(rename is AppResult.Failure && rename.error is AppError.Validation)
        val self = editor.perform(CatalogAction.MoveProject("p1", "p1"))
        assertTrue(self is AppResult.Failure && self.error is AppError.Validation)
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `starring a project puts its star and reads the counts again`() = runTest {
        reply(200, """{"id":"p1","starred":true}""")
        val action = CatalogAction.StarProject("p1", "Launch", starred = true)
        assertEquals(AppResult.Success(CatalogDone.DONE), editor.perform(action))
        val request = server.takeRequest()
        assertEquals("PUT", request.method)
        assertEquals("/api/v1/projects/p1/star", request.path)
        assertEquals("""{"starred":true}""", request.body.readUtf8())
        assertEquals(listOf<CatalogAction>(action), refreshed)
    }

    @Test
    fun `a project target is sent as typed words, and clearing sends null`() = runTest {
        reply(200, Fixtures.load("project_get"))
        reply(200, Fixtures.load("project_get"))
        val set = CatalogAction.SetProjectTarget("p1", "Launch", " end of next month ")
        assertEquals(AppResult.Success(CatalogDone.DONE), editor.perform(set))
        val first = server.takeRequest()
        assertEquals("PATCH", first.method)
        assertEquals("/api/v1/projects/p1", first.path)
        assertEquals("""{"target":"end of next month"}""", first.body.readUtf8())
        editor.perform(CatalogAction.SetProjectTarget("p1", "Launch", null))
        assertEquals("""{"target":null}""", server.takeRequest().body.readUtf8())
    }

    @Test
    fun `unstarring offers starring again as its undo`() {
        assertEquals(
            CatalogAction.StarProject("p1", "Launch", starred = true),
            CatalogAction.StarProject("p1", "Launch", starred = false).undo()
        )
    }

    @Test
    fun `archiving a project patches it archived`() = runTest {
        reply(200, Fixtures.load("project_get"))
        editor.perform(CatalogAction.ArchiveProject("p1"))
        val request = server.takeRequest()
        assertEquals("PATCH", request.method)
        assertEquals("/api/v1/projects/p1", request.path)
        assertEquals("""{"archived":true}""", request.body.readUtf8())
    }

    @Test
    fun `tag rename merge and delete find the tag by name and address it by id`() = runTest {
        val tags = """{"items":[{"id":"t1","name":"a","item_count":2},{"id":"t2","name":"b","item_count":1}]}"""
        val tag = """{"id":"t1","name":"b","item_count":2}"""
        listOf(tags, tag, tags, tag, tags).forEach { reply(200, it) }
        reply(204, "")
        assertEquals(AppResult.Success(CatalogDone.DONE), editor.perform(CatalogAction.RenameTag("A", "#b")))
        assertEquals(AppResult.Success(CatalogDone.DONE), editor.perform(CatalogAction.MergeTag("a", "b")))
        assertEquals(AppResult.Success(CatalogDone.DONE), editor.perform(CatalogAction.DeleteTag("a")))
        val sent = (1..server.requestCount).map { server.takeRequest() }.filter { it.method != "GET" }
        assertEquals(
            listOf("PATCH /api/v1/tags/t1", "PATCH /api/v1/tags/t1", "DELETE /api/v1/tags/t1"),
            sent.map { "${it.method} ${it.path}" }
        )
        // A merge is a rename onto the name the other tag has.
        assertEquals(listOf("""{"name":"b"}""", """{"name":"b"}""", ""), sent.map { it.body.readUtf8() })
    }

    @Test
    fun `a tag that is not in the list is not found, nothing is changed and the list is read again`() = runTest {
        reply(200, """{"items":[{"id":"t1","name":"a","item_count":2}]}""")
        val action = CatalogAction.DeleteTag("ghost")
        assertEquals(AppError.NotFound, editor.perform(action).errorOrNull())
        assertEquals(1, server.requestCount)
        // The phone listed a tag the server no longer has, so its list is out of date.
        assertEquals(listOf<CatalogAction>(action), refreshed)
    }

    @Test
    fun `a refusal because the copy here is out of date reads it again`() = runTest {
        reply(404, Fixtures.load("error_404_project"))
        val gone = CatalogAction.RenameProject("p1", "Infra")
        assertEquals(AppError.NotFound, editor.perform(gone).errorOrNull())
        reply(409, Fixtures.load("error_409_saved_view_name"))
        val taken = CatalogAction.SaveView("Mine", TaskQuery())
        assertTrue(editor.perform(taken).errorOrNull() is AppError.Conflict)
        assertEquals(listOf(gone, taken), refreshed)
    }

    @Test
    fun `a failed call that changed nothing here reports the error and reads nothing again`() = runTest {
        reply(500, "")
        assertTrue(editor.perform(CatalogAction.RenameProject("p1", "Infra")).errorOrNull() is AppError.ServerTrouble)
        assertTrue(refreshed.isEmpty())
    }

    @Test
    fun `blank names are refused before any request`() = runTest {
        assertTrue(editor.perform(CatalogAction.RenameProject("p", " ")).errorOrNull() is AppError.Validation)
        assertTrue(editor.perform(CatalogAction.RenameTag("a", "")).errorOrNull() is AppError.Validation)
        assertTrue(editor.perform(CatalogAction.MergeTag("a", "  ")).errorOrNull() is AppError.Validation)
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `offline or a key that cannot write sends nothing`() = runTest {
        online = false
        assertEquals(
            AppError.NotAllowed(AppError.NotAllowed.Reason.OFFLINE),
            editor.perform(CatalogAction.DeleteTag("a")).errorOrNull()
        )
        online = true
        canWrite = false
        assertEquals(
            AppError.NotAllowed(AppError.NotAllowed.Reason.READ_ONLY_KEY),
            editor.perform(CatalogAction.DeleteTag("a")).errorOrNull()
        )
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `saving a view posts its page, name and state with showDone as a boolean`() = runTest {
        reply(200, Fixtures.load("saved_view_create"))
        val query = TaskQuery(TaskTab.OVERDUE, "#ops", true, TaskGroup.PROJECT, TaskOrder.PRIORITY)
        assertEquals(AppResult.Success(CatalogDone.DONE), editor.perform(CatalogAction.SaveView(" Ops ", query, "k1")))
        val request = server.takeRequest()
        assertEquals("/api/v1/saved-views", request.path)
        assertEquals(
            """{"scope":"tasks","name":"Ops","idempotency_key":"k1","state":{"tab":"overdue","q":"#ops","showDone":true,"group":"project","order":"priority"}}""",
            request.body.readUtf8()
        )
    }

    @Test
    fun `deleting a view sends a delete and a repeat is not found`() = runTest {
        reply(200, "{\"ok\": true}")
        assertEquals(AppResult.Success(CatalogDone.DONE), editor.perform(CatalogAction.DeleteView("v1")))
        val request = server.takeRequest()
        assertEquals("DELETE", request.method)
        assertEquals("/api/v1/saved-views/v1", request.path)
        reply(404, Fixtures.load("error_404_saved_view"))
        assertEquals(AppError.NotFound, editor.perform(CatalogAction.DeleteView("v1")).errorOrNull())
    }

    @Test
    fun `renaming a view patches its name and a blank name is refused`() = runTest {
        reply(200, "{}")
        assertEquals(AppResult.Success(CatalogDone.DONE), editor.perform(CatalogAction.RenameView("v1", " Late ")))
        val request = server.takeRequest()
        assertEquals("PATCH", request.method)
        assertEquals("/api/v1/saved-views/v1", request.path)
        assertEquals("""{"name":"Late"}""", request.body.readUtf8())
        assertTrue(editor.perform(CatalogAction.RenameView("v1", " ")).errorOrNull() is AppError.Validation)
    }

    @Test
    fun `a duplicate view name is a conflict and a blank name is refused`() = runTest {
        reply(409, Fixtures.load("error_409_saved_view_name"))
        val duplicate = editor.perform(CatalogAction.SaveView("Same", TaskQuery())).errorOrNull()
        assertTrue(duplicate is AppError.Conflict)
        assertTrue(editor.perform(CatalogAction.SaveView(" ", TaskQuery())).errorOrNull() is AppError.Validation)
    }

    @Test
    fun `an admin key switches a rule and syncs one source or all`() = runTest {
        reply(200, Fixtures.load("agents_rules"))
        reply(200, syncAnswer("github", "ok"))
        reply(200, Fixtures.load("sources_sync_all_wait"))
        val action = CatalogAction.SetRule("hold_deletes", true, "Hold deletes")
        assertEquals(AppResult.Success(CatalogDone.DONE), editor.perform(action))
        assertEquals(AppResult.Success(CatalogDone.DONE), editor.perform(CatalogAction.SyncSource("github")))
        assertEquals(AppResult.Success(CatalogDone.DONE), editor.perform(CatalogAction.SyncAll))
        val rule = server.takeRequest()
        assertEquals("PATCH /api/v1/agent-rules/hold_deletes", "${rule.method} ${rule.path}")
        assertEquals("""{"enabled":true}""", rule.body.readUtf8())
        val one = server.takeRequest()
        assertEquals("POST", one.method)
        assertEquals("/api/v1/sources/sync", one.path)
        assertEquals("""{"source":"github"}""", one.body.readUtf8())
        val all = server.takeRequest()
        assertEquals("POST", all.method)
        assertEquals("/api/v1/sources/sync", all.path)
        assertEquals("{}", all.body.readUtf8())
    }

    @Test
    fun `a sync still running on the server is reported as running`() = runTest {
        reply(200, syncAnswer("github", "running"))
        assertEquals(AppResult.Success(CatalogDone.STILL_RUNNING), editor.perform(CatalogAction.SyncSource("github")))
    }

    @Test
    fun `a sync that failed on the server is a failure with its reason`() = runTest {
        reply(200, """{"results":{"github":{"outcome":"failed","error":"401 Bad credentials","items_upserted":0}}}""")
        assertEquals(
            AppError.SyncFailed("failed", "401 Bad credentials"),
            editor.perform(CatalogAction.SyncSource("github")).errorOrNull()
        )
    }

    @Test
    fun `a source that is not set up cannot sync`() = runTest {
        reply(200, syncAnswer("dropbox", "not_configured"))
        assertEquals(
            AppError.SyncFailed("not_configured", null),
            editor.perform(CatalogAction.SyncSource("dropbox")).errorOrNull()
        )
    }

    @Test
    fun `an answer without the source asked for is a bad response`() = runTest {
        reply(200, syncAnswer("notion", "ok"))
        assertTrue(editor.perform(CatalogAction.SyncSource("github")).errorOrNull() is AppError.BadResponse)
    }

    @Test
    fun `disconnect forgets the sign-in and deletes the items only when asked`() = runTest {
        reply(200, disconnectAnswer(purged = 0))
        reply(200, disconnectAnswer(purged = 12))
        val keep = CatalogAction.DisconnectSource("github", "GitHub", purge = false)
        assertEquals(AppResult.Success(CatalogDone.DONE), editor.perform(keep))
        assertEquals(AppResult.Success(CatalogDone.DONE), editor.perform(keep.copy(purge = true)))
        assertEquals(
            "DELETE /api/v1/sources/github/credentials",
            server.takeRequest().let { "${it.method} ${it.path}" }
        )
        assertEquals(
            "DELETE /api/v1/sources/github/credentials?purge_items=true",
            server.takeRequest().let { "${it.method} ${it.path}" }
        )
    }

    @Test
    fun `a sign-in set in the server's environment keeps the source connected and says so`() = runTest {
        reply(200, disconnectAnswer(purged = 0, env = """[{"env_var":"NOTESMCP_GITHUB_TOKEN","field":"token"}]"""))
        val action = CatalogAction.DisconnectSource("github", "GitHub", purge = false)
        assertEquals(AppResult.Success(CatalogDone.STILL_CONNECTED), editor.perform(action))
    }

    @Test
    fun `a key without admin cannot disconnect a source`() = runTest {
        admin = false
        val action = CatalogAction.DisconnectSource("github", "GitHub", purge = true)
        assertEquals(
            AppError.NotAllowed(AppError.NotAllowed.Reason.ADMIN_REQUIRED),
            editor.perform(action).errorOrNull()
        )
        assertEquals(0, server.requestCount)
    }

    private fun disconnectAnswer(purged: Int, env: String = "[]") =
        """{"ok":true,"removed_fields":["token"],"items_purged":$purged,"items_kept":0,""" +
            """"configured":false,"env_overrides":$env}"""

    private fun syncAnswer(name: String, outcome: String) =
        """{"results":{"$name":{"items_upserted":0,"items_deleted":0,"duration_ms":0,"outcome":"$outcome","error":null}}}"""

    @Test
    fun `a write key without admin is refused for rules and sync before any request`() = runTest {
        admin = false
        val denied = AppError.NotAllowed(AppError.NotAllowed.Reason.ADMIN_REQUIRED)
        assertEquals(denied, editor.perform(CatalogAction.SetRule("hold_deletes", true, "Hold deletes")).errorOrNull())
        assertEquals(denied, editor.perform(CatalogAction.SyncSource("github")).errorOrNull())
        assertEquals(denied, editor.perform(CatalogAction.SyncAll).errorOrNull())
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `the server refusing a non admin key is reported as a scope problem`() = runTest {
        reply(403, Fixtures.load("error_403_scope_admin_needed"))
        assertEquals(AppError.Forbidden("admin"), editor.perform(CatalogAction.SyncAll).errorOrNull())
    }

    @Test
    fun `an admin deletes archived items for good or empties the archive with the confirmation phrase`() = runTest {
        reply(200, Fixtures.load("archive_delete"))
        reply(200, Fixtures.load("archive_delete"))
        assertEquals(AppResult.Success(CatalogDone.DONE), editor.perform(CatalogAction.DeleteForever(listOf("a", "b"))))
        assertEquals(AppResult.Success(CatalogDone.DONE), editor.perform(CatalogAction.EmptyArchive(2)))
        val one = server.takeRequest()
        assertEquals("POST", one.method)
        assertEquals("/api/v1/archive/purge", one.requestUrl!!.encodedPath)
        assertEquals("""{"ids":["a","b"]}""", one.body.readUtf8())
        val all = server.takeRequest()
        assertEquals("POST", all.method)
        assertEquals("/api/v1/archive/purge", all.requestUrl!!.encodedPath)
        assertEquals("""{"all":true,"confirm":"EMPTY ARCHIVE"}""", all.body.readUtf8())
    }

    @Test
    fun `permanent delete is refused for a key that is not admin and for an empty selection`() = runTest {
        assertTrue(editor.perform(CatalogAction.DeleteForever(emptyList())).errorOrNull() is AppError.Validation)
        admin = false
        val denied = AppError.NotAllowed(AppError.NotAllowed.Reason.ADMIN_REQUIRED)
        assertEquals(denied, editor.perform(CatalogAction.DeleteForever(listOf("a"))).errorOrNull())
        assertEquals(denied, editor.perform(CatalogAction.EmptyArchive(2)).errorOrNull())
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `a new project is created with its name and a key the server can recognise`() = runTest {
        reply(200, Fixtures.load("project_create"))
        val action = CatalogAction.CreateProject("  Launch plan  ", idempotencyKey = "key-1")
        assertEquals(AppResult.Success(CatalogDone.DONE), editor.perform(action))
        val request = server.takeRequest()
        assertEquals("/api/v1/projects", request.path)
        assertEquals("""{"name":"Launch plan","idempotency_key":"key-1"}""", request.body.readUtf8())
        assertEquals(listOf<CatalogAction>(action), refreshed)
    }

    @Test
    fun `a new tag is created without a leading hash`() = runTest {
        reply(200, Fixtures.load("tag_create"))
        assertEquals(AppResult.Success(CatalogDone.DONE), editor.perform(CatalogAction.CreateTag(" #urgent ")))
        val request = server.takeRequest()
        assertEquals("POST", request.method)
        assertEquals("/api/v1/tags", request.path)
        assertEquals("""{"name":"urgent"}""", request.body.readUtf8())
    }

    @Test
    fun `a blank name is refused before any request`() = runTest {
        assertTrue(editor.perform(CatalogAction.CreateProject("   ")).errorOrNull() is AppError.Validation)
        assertTrue(editor.perform(CatalogAction.CreateTag("#")).errorOrNull() is AppError.Validation)
        assertEquals(0, server.requestCount)
        assertTrue(refreshed.isEmpty())
    }

    @Test
    fun `creating needs a write key and a connection`() = runTest {
        canWrite = false
        assertEquals(
            AppError.NotAllowed(AppError.NotAllowed.Reason.READ_ONLY_KEY),
            editor.perform(CatalogAction.CreateProject("x")).errorOrNull()
        )
        canWrite = true
        online = false
        assertEquals(
            AppError.NotAllowed(AppError.NotAllowed.Reason.OFFLINE),
            editor.perform(CatalogAction.CreateTag("x")).errorOrNull()
        )
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `a refused create is reported and the lists are not refreshed`() = runTest {
        reply(422, Fixtures.load("error_422_tag_blank"))
        assertTrue(editor.perform(CatalogAction.CreateTag("x")).errorOrNull() is AppError.Validation)
        assertTrue(refreshed.isEmpty())
    }

    @Test
    fun `restoring a project patches it unarchived and says when it went to the top level`() = runTest {
        reply(200, """{"id":"p1","name":"Ledger","archived":false,"moved_to_root":true}""")
        val result = editor.perform(CatalogAction.UnarchiveProject("p1", "Ledger"))
        assertEquals(AppResult.Success(CatalogDone.MOVED_TO_ROOT), result)
        val request = server.takeRequest()
        assertEquals("PATCH /api/v1/projects/p1", "${request.method} ${request.path}")
        assertEquals("""{"archived":false}""", request.body.readUtf8())
    }

    @Test
    fun `a same-name sibling refusal keeps the server's message`() = runTest {
        reply(409, """{"code":"conflict","message":"A project named Payments already exists here","details":{}}""")
        val result = editor.perform(CatalogAction.RenameProject("p2", "payments"))
        assertEquals(
            AppError.Conflict("A project named Payments already exists here"),
            (result as AppResult.Failure).error
        )
    }

    @Test
    fun `an agent action posts to its own route`() = runTest {
        reply(200, "{}")
        val stop = CatalogAction.RunAgent("a1", "Planner", AgentMainAction.STOP)
        assertEquals(AppResult.Success(CatalogDone.DONE), editor.perform(stop))
        val sent = server.takeRequest()
        assertEquals("POST", sent.method)
        assertEquals("/api/v1/agents/a1/stop", sent.path)
    }

    @Test
    fun `stopping an answer posts to its own route, not restart`() = runTest {
        reply(200, "{}")
        val stop = CatalogAction.RunAgent("a1", "Planner", AgentMainAction.STOP_ANSWER)
        assertEquals(AppResult.Success(CatalogDone.DONE), editor.perform(stop))
        assertEquals("/api/v1/agents/a1/stop-answer", server.takeRequest().path)
    }

    @Test
    fun `a key without admin is refused agent actions before any request`() = runTest {
        admin = false
        val denied = AppError.NotAllowed(AppError.NotAllowed.Reason.ADMIN_REQUIRED)
        val start = CatalogAction.RunAgent("a1", "Planner", AgentMainAction.START)
        assertEquals(denied, editor.perform(start).errorOrNull())
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `starting a run says when it only waits for its turn`() = runTest {
        val page = Fixtures.load("agent_run_view")
        val start = CatalogAction.StartRun("r1", "Login fails")
        reply(200, page.replace("\"status\": \"waiting\"", "\"status\": \"queued\""))
        assertEquals(AppResult.Success(CatalogDone.QUEUED), editor.perform(start))
        assertEquals("/api/v1/agent-runs/r1/start", server.takeRequest().path)
        reply(200, page.replace("\"status\": \"waiting\"", "\"status\": \"working\""))
        assertEquals(AppResult.Success(CatalogDone.DONE), editor.perform(start))
    }
}
