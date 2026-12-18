package app.notesmcp.android.data.repository

import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.core.connectivity.ConnectivityMonitor
import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.local.ItemEntity
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Connection
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.domain.model.RecordHit
import app.notesmcp.android.domain.model.RecordMatches
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.test.runTest
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class DefaultSearchRepositoryTest {
    private lateinit var server: MockWebServer
    private lateinit var api: NotesApi

    private val dispatchers = object : AppDispatchers {
        override val main: CoroutineDispatcher = Dispatchers.Unconfined
        override val io: CoroutineDispatcher = Dispatchers.Unconfined
        override val default: CoroutineDispatcher = Dispatchers.Unconfined
    }

    private val hit = RecordHit("r1", "Backend Engineer", "Job", "p1", "Job hunt")

    @Before
    fun setUp() {
        server = MockWebServer().apply { start() }
        server.enqueue(MockResponse().setBody("""{"items":[],"next_cursor":null}"""))
        server.enqueue(MockResponse().setBody("""{"items":[]}"""))
        val connection = object : Connection {
            override fun baseUrl(): String = server.url("/").toString()

            override fun apiKey(): String = "nmcp_abc.secret"
        }
        api = NotesApi(ApiClient(OkHttpClient(), connection, dispatchers))
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    private fun connectivity(online: Boolean) = object : ConnectivityMonitor {
        override val state: StateFlow<ConnectionState> =
            MutableStateFlow(if (online) ConnectionState.ONLINE else ConnectionState.OFFLINE)
    }

    private val noNotes = object : Resource<List<NoteSummary>> {
        override fun observe(): Flow<Cached<List<NoteSummary>>?> = flowOf(null)

        override suspend fun refresh(): AppResult<Unit> = AppResult.Success(Unit)
    }

    private val noSavedTitles: suspend (String, Int) -> List<ItemEntity> = { _, _ -> emptyList() }

    private fun repository(online: Boolean, records: RecordSearch) =
        DefaultSearchRepository(api, noSavedTitles, noNotes, connectivity(online), records)

    @Test
    fun `online results count every matching record, not only the first page`() = runTest {
        val result = repository(true) { _, _ -> AppResult.Success(RecordMatches(listOf(hit), 28)) }.search("filler")
        assertEquals(28, (result as AppResult.Success).value.recordsTotal)
    }

    @Test
    fun `online results carry the records that match`() = runTest {
        val result = repository(true) { _, _ -> AppResult.Success(RecordMatches(listOf(hit), 1)) }.search("backend")
        assertEquals(listOf(hit), (result as AppResult.Success).value.records)
    }

    @Test
    fun `a failing record search does not take the item results with it`() = runTest {
        val result = repository(true) { _, _ -> AppResult.Failure(AppError.NotFound) }.search("backend")
        assertTrue(result is AppResult.Success)
        assertTrue((result as AppResult.Success).value.records.isEmpty())
        assertFalse(result.value.fromSavedData)
    }

    @Test
    fun `offline asks the server for no records`() = runTest {
        var asked = false
        val offline = repository(false) { _, _ ->
            asked = true
            AppResult.Success(RecordMatches(listOf(hit), 1))
        }
        assertTrue(offline.search("x") is AppResult.Success)
        assertFalse(asked)
    }

    @Test
    fun `more records are asked for after the page the first one ended`() = runTest {
        val asked = mutableListOf<String?>()
        val repo = repository(true) { _, cursor ->
            asked += cursor
            AppResult.Success(RecordMatches(listOf(hit), 28, nextCursor = "c2"))
        }
        val first = (repo.search("filler") as AppResult.Success).value
        assertEquals("c2", first.recordsCursor)
        repo.moreRecords("filler", "c2")
        assertEquals(listOf(null, "c2"), asked)
    }

    @Test
    fun `an empty search carries the spelling the server suggests and how many it finds`() = runTest {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse =
                if (request.path.orEmpty().contains("queries/search")) {
                    MockResponse().setBody("""{"items":[],"did_you_mean":"osprey","did_you_mean_count":2}""")
                } else {
                    MockResponse().setBody("""{"items":[]}""")
                }
        }
        val repo = repository(true) { _, _ -> AppResult.Success(RecordMatches(emptyList(), 0)) }
        val found = (repo.search("ospray") as AppResult.Success).value
        assertEquals("osprey", found.didYouMean)
        assertEquals(2, found.didYouMeanCount)
    }
}
