package app.notesmcp.android.data.repository

import android.content.Context
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.core.connectivity.ConnectivityMonitor
import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.local.AppDatabase
import app.notesmcp.android.data.local.ItemEntity
import app.notesmcp.android.data.local.SnapshotEntity
import app.notesmcp.android.data.local.SyncedItem
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Connection
import app.notesmcp.android.data.remote.MapApi
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.data.remote.ProjectsApi
import app.notesmcp.android.domain.model.MapCluster
import app.notesmcp.android.domain.model.MapOverview
import app.notesmcp.android.domain.model.TodayContent
import java.time.Instant
import java.time.LocalDate
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class ReadRepositoryTest {
    private lateinit var db: AppDatabase
    private lateinit var server: MockWebServer
    private lateinit var reads: ReadRepository
    private lateinit var search: SearchRepository
    private val routes = mutableMapOf<String, MockResponse>()
    private val requests = mutableListOf<String>()
    private val connectivity = object : ConnectivityMonitor {
        override val state = MutableStateFlow(ConnectionState.ONLINE)
    }
    private val clock = AppClock { Instant.parse("2026-11-13T12:00:00Z") }

    private fun fixture(name: String): String =
        checkNotNull(javaClass.classLoader?.getResourceAsStream("$name.json")) { "missing fixture $name" }
            .bufferedReader().use { it.readText() }

    private fun ok(body: String) = MockResponse().setResponseCode(200).setBody(body)

    /** Answers by full path and query, checked first. */
    private val exact = mutableMapOf<String, MockResponse>()

    private lateinit var maps: MapRepository

    @Before
    fun setUp() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        db = Room.inMemoryDatabaseBuilder(context, AppDatabase::class.java).allowMainThreadQueries().build()
        server = MockWebServer().apply {
            dispatcher = object : Dispatcher() {
                override fun dispatch(request: RecordedRequest): MockResponse {
                    requests += request.path.orEmpty()
                    return exact[request.path] ?: routes[request.path?.substringBefore('?')]
                        ?: MockResponse().setResponseCode(404)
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
            override fun baseUrl() = server.url("/").toString()

            override fun apiKey() = "nmcp_test.key"
        }
        val client = ApiClient(OkHttpClient(), connection, dispatchers)
        val api = NotesApi(client)
        reads = ReadRepository(
            api,
            db.snapshotDao(),
            db.itemDao(),
            ApiClient.defaultJson,
            clock,
            Dispatchers.IO,
            ProjectsApi(client)
        )
        search = DefaultSearchRepository(api, db.itemDao()::searchTitles, reads.notes(), connectivity)
        maps = MapRepository(MapApi(client), db.snapshotDao(), ApiClient.defaultJson, clock, Dispatchers.IO)
    }

    @After
    fun tearDown() {
        server.shutdown()
        db.close()
    }

    @Test
    fun aRefreshSavesTheAnswerAndTheScreenReadsItBack() = runBlocking {
        routes["/api/v1/sources"] = ok(fixture("sources"))
        val sources = reads.sources()
        assertNull(sources.observe().first())
        assertTrue(sources.refresh() is AppResult.Success)
        val cached = sources.observe().first()
        assertEquals("local", cached?.value?.first()?.name)
        assertEquals(clock.now(), cached?.fetchedAt)
    }

    @Test
    fun aFailedRefreshKeepsWhatWasSaved() = runBlocking {
        routes["/api/v1/sources"] = ok(fixture("sources"))
        val sources = reads.sources()
        sources.refresh()
        routes["/api/v1/sources"] = MockResponse().setResponseCode(503).setBody("down")
        val result = sources.refresh()
        assertEquals(AppError.ServerTrouble(503), (result as AppResult.Failure).error)
        assertEquals("local", sources.observe().first()?.value?.first()?.name)
    }

    @Test
    fun anAnswerThatCannotBeMappedNeverReplacesAGoodOne() = runBlocking {
        val item = reads.item("01M7B38CR2SH15KW7PQAS8DZZC")
        routes["/api/ui/items/01M7B38CR2SH15KW7PQAS8DZZC/view"] = ok(fixture("item_view_overdue"))
        item.refresh()
        val good = item.observe().first()?.value
        routes["/api/ui/items/01M7B38CR2SH15KW7PQAS8DZZC/view"] =
            ok(fixture("item_view_overdue").replace("\"status\": \"overdue\"", "\"status\": \"sideways\""))
        val result = item.refresh()
        assertTrue((result as AppResult.Failure).error is AppError.BadResponse)
        assertEquals(good, item.observe().first()?.value)
    }

    @Test
    fun anItemTheServerNoLongerHasIsForgotten() = runBlocking {
        val path = "/api/ui/items/01M7B38CR2SH15KW7PQAS8DZZC/view"
        val item = reads.item("01M7B38CR2SH15KW7PQAS8DZZC")
        routes[path] = ok(fixture("item_view_overdue"))
        item.refresh()
        assertNotNull(item.observe().first())
        routes[path] = MockResponse().setResponseCode(404)
            .setBody("""{"code":"not_found","message":"item not found","details":{}}""")
        val result = item.refresh()
        assertEquals(AppError.NotFound, (result as AppResult.Failure).error)
        assertNull(item.observe().first())
    }

    @Test
    fun anItemSurvivesAServerErrorOnRefresh() = runBlocking {
        val path = "/api/ui/items/01M7B38CR2SH15KW7PQAS8DZZC/view"
        val item = reads.item("01M7B38CR2SH15KW7PQAS8DZZC")
        routes[path] = ok(fixture("item_view_overdue"))
        item.refresh()
        routes[path] = MockResponse().setResponseCode(503)
        item.refresh()
        assertNotNull(item.observe().first())
    }

    @Test
    fun aSavedAnswerThatNoLongerParsesReadsAsEmptyInsteadOfCrashing() = runBlocking {
        db.snapshotDao().save(SnapshotEntity("sources", "{not json", 1L))
        assertNull(reads.sources().observe().first())
    }

    @Test
    fun notesFollowTheServersCursorToTheLastPage() = runBlocking {
        val page = fixture("find_items_notes_compact")
        routes["/api/v1/queries/find-items"] = ok(
            page.replace(
                "\"truncated\": false",
                "\"truncated\": true"
            ).replace("\"next_cursor\": null", "\"next_cursor\": \"abc\"")
        )
        val first = reads.notes()
        // Second call returns the plain last page: the loop stops when truncated is false.
        routes["/api/v1/queries/find-items"] = ok(page)
        assertTrue(first.refresh() is AppResult.Success)
        assertTrue(first.observe().first()!!.value.isNotEmpty())
    }

    @Test
    fun archiveKeepsOnlyArchivedItems() = runBlocking {
        routes["/api/v1/queries/find-items"] = ok(fixture("find_items_archived"))
        val archive = reads.archive()
        archive.refresh()
        val page = archive.observe().first()!!.value
        assertTrue(page.notes.isNotEmpty() && page.notes.all { it.archived })
    }

    @Test
    fun agentsAreSavedFromTwoCalls() = runBlocking {
        routes["/api/v1/agents/connected-keys"] = ok(fixture("agents_connected_keys"))
        routes["/api/v1/agents/rules"] = ok(fixture("agents_rules"))
        val agents = reads.agents()
        assertTrue(agents.refresh() is AppResult.Success)
        val overview = agents.observe().first()!!.value
        assertTrue(overview.keys.isNotEmpty() && overview.rules.isNotEmpty())
    }

    @Test
    fun oneFailingCallMeansNothingIsSavedForAnAgentsScreen() = runBlocking {
        routes["/api/v1/agents/connected-keys"] = ok(fixture("agents_connected_keys"))
        routes["/api/v1/agents/rules"] = MockResponse().setResponseCode(500).setBody("x")
        val agents = reads.agents()
        assertTrue(agents.refresh() is AppResult.Failure)
        assertNull(agents.observe().first())
    }

    @Test
    fun insightsJoinStatsWithProjectNames() = runBlocking {
        routes["/api/v1/queries/stats"] = ok(fixture("queries_stats"))
        routes["/api/v1/projects"] = ok(fixture("projects_list"))
        val insights = reads.insights()
        insights.refresh()
        assertTrue(insights.observe().first()!!.value.byProject.any { it.projectName == "Payments revamp" })
    }

    @Test
    fun inboxCombinesChangesSourcesAndTodaysDueTasks() = runBlocking {
        routes["/api/v1/inbox/changes"] = ok(fixture("inbox_changes"))
        routes["/api/v1/sources"] = ok(fixture("sources"))
        val todayContent = TodayContent(LocalDate.of(2026, 11, 13), emptyList(), emptyList(), emptyList(), emptyList())
        val today = object : Resource<TodayContent> {
            override fun observe() = MutableStateFlow<Cached<TodayContent>?>(Cached(todayContent, clock.now()))

            override suspend fun refresh(): AppResult<Unit> = AppResult.Success(Unit)
        }
        val inbox = reads.inboxContent(today)
        assertTrue(inbox.refresh() is AppResult.Success)
        val content = inbox.observe().first()!!.value
        assertTrue(content.changes.isNotEmpty())
        assertTrue("a healthy local source is not listed", content.sources.isEmpty())
    }

    @Test
    fun onlineSearchUsesTheServerAndJump() = runBlocking {
        routes["/api/v1/queries/find-items"] = ok(fixture("search"))
        routes["/api/ui/palette"] = ok(fixture("palette"))
        val found = (search.search("ledger") as AppResult.Success).value
        assertTrue(!found.fromSavedData)
        assertTrue(found.items.isNotEmpty())
        assertTrue(found.jump.isNotEmpty())
        assertTrue(requests.any { it.contains("q=ledger") })
    }

    @Test
    fun searchStillWorksWhenOnlyJumpFails() = runBlocking {
        routes["/api/v1/queries/find-items"] = ok(fixture("search"))
        val found = (search.search("ledger") as AppResult.Success).value
        assertTrue(found.jump.isEmpty())
        assertTrue(found.items.isNotEmpty())
    }

    @Test
    fun aServerErrorOnSearchIsReported() = runBlocking {
        routes["/api/v1/queries/find-items"] = MockResponse().setResponseCode(500).setBody("x")
        assertTrue((search.search("x") as AppResult.Failure).error is AppError.ServerTrouble)
    }

    private fun savedItem(id: String, title: String) = SyncedItem(
        ItemEntity(id, title, true, false, null, null, "local", null, "2026-11-13T00:00:00+00:00", false, 1L),
        null,
        emptyList()
    )

    @Test
    fun offlineSearchFindsSavedTasksByTitleAndSaysSo() = runBlocking {
        connectivity.state.value = ConnectionState.OFFLINE
        db.itemDao().replaceScopes(
            mapOf(
                "s" to listOf(savedItem("a", "Rotate the Stripe secret"), savedItem("b", "Pick an icon"))
            )
        )
        val found = (search.search("stripe") as AppResult.Success).value
        assertTrue(found.fromSavedData)
        assertEquals(listOf("a"), found.items.map { it.id })
        assertTrue(found.jump.isEmpty())
        assertEquals(0, requests.size)
    }

    @Test
    fun offlineSearchTreatsPercentAndUnderscoreAsPlainText() = runBlocking {
        connectivity.state.value = ConnectionState.OFFLINE
        db.itemDao().replaceScopes(
            mapOf(
                "s" to listOf(savedItem("a", "100% done"), savedItem("b", "a_b"), savedItem("c", "ab"))
            )
        )
        assertEquals(listOf("a"), (search.search("%") as AppResult.Success).value.items.map { it.id })
        assertEquals(listOf("b"), (search.search("_") as AppResult.Success).value.items.map { it.id })
    }

    @Test
    fun offlineSearchAlsoFindsSavedNotes() = runBlocking {
        connectivity.state.value = ConnectionState.OFFLINE
        routes["/api/v1/queries/find-items"] = ok(fixture("find_items_notes_compact"))
        val notes = reads.notes()
        notes.refresh()
        val title = notes.observe().first()!!.value.first().title
        val found = (search.search(title.take(6)) as AppResult.Success).value
        assertTrue(found.items.any { it.title == title })
    }

    @Test
    fun savedItemSnapshotsAreTrimmedToTheMostRecent() = runBlocking {
        val dao = db.snapshotDao()
        (1..230).forEach { dao.save(SnapshotEntity("item:%03d".format(it), "{}", it.toLong())) }
        dao.save(SnapshotEntity("notes", "{}", 0L))
        dao.trimItemSnapshots()
        val kept = db.openHelper.readableDatabase.query(
            "SELECT COUNT(*) FROM snapshots WHERE cacheKey LIKE 'item:%'"
        ).use {
            it.moveToFirst()
            it.getInt(0)
        }
        assertEquals(200, kept)
        assertNotNull(dao.observe("notes").first())
        assertNull(dao.observe("item:001").first())
        assertNotNull(dao.observe("item:230").first())
    }

    private val node = """{"id":"a","title":"A","status":"open"},{"id":"b","title":"B","status":"waiting"}"""

    @Test
    fun aLargeMapListsProjectClusters() = runBlocking {
        exact["/api/ui/map/clusters"] = ok(
            """{"view":"clusters","total":3925,"threshold":120,"clusters":[""" +
                """{"project_id":"p1","name":"Payments","path":"Eng / Payments","nodes":140,"blocked":61,"overdue":9}]}"""
        )
        maps.overview().refresh()
        val overview = maps.overview().observe().first()?.value as MapOverview.Clusters
        assertEquals(3925, overview.total)
        assertEquals(MapCluster("p1", "Eng / Payments", 140, 61, 9), overview.clusters.single())
    }

    @Test
    fun aSmallMapReadsTheMapItems() = runBlocking {
        exact["/api/ui/map/clusters"] = ok("""{"view":"clusters","total":2,"threshold":120,"clusters":[]}""")
        exact["/api/ui/map"] = ok("""{"view":"map","nodes":[$node],"blocks":[["a","b"]],"total":2}""")
        maps.overview().refresh()
        val board = maps.overview().observe().first()?.value as MapOverview.Board
        assertEquals(2, board.graph.nodes.size)
        assertEquals(listOf("a" to "b"), board.graph.blocks)
    }

    @Test
    fun theSavedTreeReadsEveryPageOfTheGraph() = runBlocking {
        exact["/api/v1/graph?limit=2000"] =
            ok("""{"items":[{"id":"a","title":"A","status":"open"}],"blocks":[],"next_cursor":"g2"}""")
        exact["/api/v1/graph?limit=2000&cursor=g2"] =
            ok("""{"items":[{"id":"b","title":"B","status":"open"}],"blocks":[["a","b"]],"next_cursor":null}""")
        assertTrue(reads.graph().refresh() is AppResult.Success)
        val graph = reads.graph().observe().first()?.value!!
        assertEquals(listOf("a", "b"), graph.nodes.map { it.id })
        assertEquals(listOf("a" to "b"), graph.blocks)
    }

    @Test
    fun anOlderServerWithoutTasksByProjectStillListsProjectsWithoutCounts() = runBlocking {
        routes["/api/v1/projects"] = ok(
            """{"items":[{"id":"p1","name":"Payments","created_at":"x","updated_at":"x"}],"total":1}"""
        )
        assertTrue(reads.projectsWithCounts().refresh() is AppResult.Success)
        val projects = reads.projectsWithCounts().observe().first()?.value.orEmpty()
        assertEquals(listOf("p1"), projects.map { it.id })
        assertEquals(null, projects.single().openTasks)
    }
}
