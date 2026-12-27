package app.notesmcp.android.data.sync

import android.content.Context
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.local.AppDatabase
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Connection
import app.notesmcp.android.data.remote.NotesApi
import java.time.Instant
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class SyncEngineTest {
    private lateinit var db: AppDatabase
    private lateinit var server: MockWebServer
    private lateinit var engine: SyncEngine
    private val routes = mutableMapOf<String, MockResponse>()

    /** Answers by full path and query, checked before [routes]: one page of a paged list each. */
    private val exact = mutableMapOf<String, MockResponse>()
    private var unauthorized = 0
    private var now = Instant.parse("2026-11-13T12:00:00Z")

    private fun fixture(name: String): String =
        checkNotNull(javaClass.classLoader?.getResourceAsStream("$name.json")) { "missing fixture $name" }
            .bufferedReader().use { it.readText() }

    @Before
    fun setUp() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        db = Room.inMemoryDatabaseBuilder(context, AppDatabase::class.java).allowMainThreadQueries().build()
        server = MockWebServer().apply {
            dispatcher = object : Dispatcher() {
                override fun dispatch(request: RecordedRequest): MockResponse =
                    exact[request.path] ?: routes[request.path?.substringBefore('?')]
                        ?: MockResponse().setResponseCode(404)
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
        val api = NotesApi(ApiClient(OkHttpClient(), connection, dispatchers))
        engine =
            SyncEngine(
                api,
                db.itemDao(),
                db.navCountsDao(),
                db.syncStateDao(),
                db.snapshotDao(),
                AppClock { now },
                { unauthorized++ }
            )
    }

    @After
    fun tearDown() {
        server.shutdown()
        db.close()
    }

    private fun ok(body: String) = MockResponse().setResponseCode(200).setBody(body)

    private fun scopeIds(scope: String) = runBlocking { db.itemDao().observeScope(scope).first().map { it.item.id } }

    @Test
    fun tasksRefreshStoresEveryTaskWithItsStatusTagsAndPriority() = runBlocking {
        routes["/api/ui/tasks/view"] = ok(fixture("tasks_view"))
        assertTrue(engine.refreshTasks() is AppResult.Success)
        val rows = db.itemDao().observeScope(SyncScope.TASKS_ALL).first()
        assertTrue(rows.size > 10)
        val withTag = rows.first { it.tags.isNotEmpty() }
        assertTrue(withTag.status != null)
        assertNotNull(rows.firstNotNullOfOrNull { it.item.priority })
    }

    @Test
    fun todayRefreshFillsAllFourGroupsInOneStep() = runBlocking {
        routes["/api/ui/today/view"] = ok(fixture("today_view"))
        assertTrue(engine.refreshToday() is AppResult.Success)
        assertTrue(scopeIds(SyncScope.TODAY_ACT_NOW).isNotEmpty())
        assertTrue(scopeIds(SyncScope.TODAY_HOLDING_UP).isNotEmpty())
        assertTrue(scopeIds(SyncScope.TODAY_REST_OF_WEEK).isNotEmpty())
    }

    @Test
    fun aHoldingUpRowDoesNotEraseTheFullRowTasksStored() = runBlocking {
        routes["/api/ui/tasks/view"] = ok(fixture("tasks_view"))
        routes["/api/ui/today/view"] = ok(fixture("today_view"))
        engine.refreshTasks()
        engine.refreshToday()
        val holding = db.itemDao().observeScope(SyncScope.TODAY_HOLDING_UP).first()
        assertTrue(holding.isNotEmpty())
        assertTrue("project kept from tasks/view", holding.any { it.item.projectName != null })
        assertTrue(holding.all { it.status != null })
    }

    @Test
    fun aFailedRefreshKeepsTheOldDataAndRecordsWhy() = runBlocking {
        routes["/api/ui/tasks/view"] = ok(fixture("tasks_view"))
        engine.refreshTasks()
        val before = scopeIds(SyncScope.TASKS_ALL)
        val firstSuccess = db.syncStateDao().get(SyncScope.TASKS)?.lastSuccessAt
        now = now.plusSeconds(600)
        routes["/api/ui/tasks/view"] = MockResponse().setResponseCode(503).setBody("down")
        val result = engine.refreshTasks()
        assertEquals(AppError.ServerTrouble(503), (result as AppResult.Failure).error)
        assertEquals(before, scopeIds(SyncScope.TASKS_ALL))
        val state = db.syncStateDao().get(SyncScope.TASKS)!!
        assertEquals(firstSuccess, state.lastSuccessAt)
        assertEquals(now.toEpochMilli(), state.lastAttemptAt)
        assertEquals("ServerTrouble", state.lastError)
    }

    @Test
    fun anUnknownStatusIsRejectedAndNothingIsHalfWritten() = runBlocking {
        routes["/api/ui/tasks/view"] = ok(fixture("tasks_view"))
        engine.refreshTasks()
        val before = scopeIds(SyncScope.TASKS_ALL)
        val broken = fixture("tasks_view").replaceFirst("\"status\": \"open\"", "\"status\": \"sideways\"")
        routes["/api/ui/tasks/view"] = ok(broken)
        val result = engine.refreshTasks()
        assertTrue((result as AppResult.Failure).error is AppError.BadResponse)
        assertEquals(before, scopeIds(SyncScope.TASKS_ALL))
    }

    @Test
    fun openTasksAreAskedForFirstAndDoneOnesSeparately() = runBlocking {
        routes["/api/ui/tasks/view"] = ok(fixture("tasks_view"))
        assertTrue(engine.refreshTasks() is AppResult.Success)
        assertEquals("false", server.takeRequest().requestUrl?.queryParameter("include_done"))
        // The second read asks for finished tasks only, never the open ones again.
        val done = server.takeRequest().requestUrl
        assertEquals("done", done?.queryParameter("tab"))
        assertEquals("false", done?.queryParameter("include_done"))
        val limits = decodeLimits(db.snapshotDao().observe(SyncScope.TASKS_LIMITS).first()?.json)
        assertEquals(4, limits?.doneTotal)
    }

    @Test
    fun aRejectedKeyIsReportedOnce() = runBlocking {
        routes["/api/ui/tasks/view"] = MockResponse().setResponseCode(401).setBody(fixture("error_401_revoked_key"))
        val result = engine.refreshTasks()
        assertEquals(AppError.Unauthorized, (result as AppResult.Failure).error)
        assertEquals(1, unauthorized)
    }

    @Test
    fun tasksTheServerDroppedDisappearOnTheNextRefresh() = runBlocking {
        routes["/api/ui/tasks/view"] = ok(fixture("tasks_view"))
        engine.refreshTasks()
        val all = scopeIds(SyncScope.TASKS_ALL)
        val trimmed = fixture(
            "tasks_view"
        ).replace(Regex("\\{\\s*\"id\": \"${all.first()}\"[\\s\\S]*?\"updated_at\": \"[^\"]+\"\\s*\\},?"), "")
        routes["/api/ui/tasks/view"] = ok(trimmed)
        engine.refreshTasks()
        assertTrue(all.first() !in scopeIds(SyncScope.TASKS_ALL))
        assertEquals(all.size - 1, scopeIds(SyncScope.TASKS_ALL).size)
    }

    @Test
    fun countsAreSavedWithTheServerTimezone() = runBlocking {
        routes["/api/ui/nav/counts"] =
            ok("""{"inbox":3,"tasks":9,"notes":2,"today":4,"sources_attention":1,"timezone":"Asia/Kolkata"}""")
        engine.refreshCounts()
        val saved = db.navCountsDao().observe().first()
        assertEquals(9, saved?.tasks)
        assertEquals("Asia/Kolkata", saved?.timezone)
    }

    @Test
    fun aServerWithoutTimezoneLeavesItNull() = runBlocking {
        routes["/api/ui/nav/counts"] = ok(fixture("nav_counts"))
        engine.refreshCounts()
        assertNull(db.navCountsDao().observe().first()?.timezone)
    }

    private fun taskPage(ids: List<String>, total: Int, next: String?) = ok(
        """{"items":[${ids.joinToString(",") {
            "{\"id\":\"$it\",\"title\":\"$it\",\"status\":\"open\",\"source\":\"local\"}"
        }}],""" +
            """"total":$total,"next_cursor":${next?.let { "\"$it\"" } ?: "null"}}"""
    )

    @Test
    fun loadMoreReadsTheNextPageAndLaterRefreshesKeepIt() = runBlocking {
        exact["/api/ui/tasks/view?include_done=false"] = taskPage(listOf("a", "b"), total = 4, next = "c2")
        exact["/api/ui/tasks/view?include_done=false&cursor=c2&limit=1000"] = taskPage(listOf("c", "d"), 4, null)
        engine.refreshTasks()
        assertEquals(listOf("a", "b"), scopeIds(SyncScope.TASKS_ALL))
        val before = decodeLimits(db.snapshotDao().observe(SyncScope.TASKS_LIMITS).first()?.json)!!
        assertTrue(before.moreOpen)
        assertEquals(4, before.openTotal)
        assertTrue(engine.loadMoreTasks() is AppResult.Success)
        assertEquals(listOf("a", "b", "c", "d"), scopeIds(SyncScope.TASKS_ALL))
        assertFalse(decodeLimits(db.snapshotDao().observe(SyncScope.TASKS_LIMITS).first()?.json)!!.moreOpen)
        engine.refreshTasks()
        assertEquals(listOf("a", "b", "c", "d"), scopeIds(SyncScope.TASKS_ALL))
    }

    @Test
    fun loadMoreAsksOnlyForTheNextPage() = runBlocking {
        exact["/api/ui/tasks/view?include_done=false"] = taskPage(listOf("a", "b"), total = 6, next = "c2")
        exact["/api/ui/tasks/view?include_done=false&cursor=c2&limit=1000"] = taskPage(listOf("c", "d"), 6, "c3")
        exact["/api/ui/tasks/view?include_done=false&cursor=c3&limit=1000"] = taskPage(listOf("e", "f"), 6, null)
        engine.refreshTasks()
        val afterRefresh = server.requestCount
        engine.loadMoreTasks()
        engine.loadMoreTasks()
        assertEquals(afterRefresh + 2, server.requestCount)
        assertEquals(listOf("a", "b", "c", "d", "e", "f"), scopeIds(SyncScope.TASKS_ALL))
    }

    @Test
    fun aSlowRefreshThatStartedBeforeLoadMoreNeverStoresTheShorterList() = runBlocking {
        exact["/api/ui/tasks/view?include_done=false"] = taskPage(listOf("a", "b"), total = 4, next = "c2")
        exact["/api/ui/tasks/view?include_done=false&cursor=c2&limit=1000"] = taskPage(listOf("c", "d"), 4, null)
        engine.refreshTasks()
        exact.getValue("/api/ui/tasks/view?include_done=false").setBodyDelay(SLOW_MS, TimeUnit.MILLISECONDS)
        val slow = async(Dispatchers.IO) { engine.refreshTasks() }
        delay(SLOW_MS / 4)
        assertTrue(engine.loadMoreTasks() is AppResult.Success)
        slow.await()
        assertEquals(listOf("a", "b", "c", "d"), scopeIds(SyncScope.TASKS_ALL))
    }

    @Test
    fun aFailedLoadMoreDoesNotMakeTheNextRefreshReadThatPage() = runBlocking {
        exact["/api/ui/tasks/view?include_done=false"] = taskPage(listOf("a", "b"), total = 4, next = "c2")
        engine.refreshTasks()
        // The next page is not served, so "Load more" fails.
        assertTrue(engine.loadMoreTasks() is AppResult.Failure)
        val before = server.requestCount
        engine.refreshTasks()
        assertEquals(before + 1, server.requestCount)
        assertEquals(listOf("a", "b"), scopeIds(SyncScope.TASKS_ALL))
    }

    private companion object {
        const val SLOW_MS = 800L
    }
}
