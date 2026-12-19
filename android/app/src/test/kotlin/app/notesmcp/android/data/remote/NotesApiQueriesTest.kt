package app.notesmcp.android.data.remote

import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppResult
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

class NotesApiQueriesTest {
    private lateinit var server: MockWebServer
    private lateinit var api: NotesApi

    private val dispatchers = object : AppDispatchers {
        override val main: CoroutineDispatcher = Dispatchers.Unconfined
        override val io: CoroutineDispatcher = Dispatchers.Unconfined
        override val default: CoroutineDispatcher = Dispatchers.Unconfined
    }

    private fun connection() = object : Connection {
        override fun baseUrl(): String = server.url("/").toString()

        override fun apiKey(): String = "nmcp_abc.secret"
    }

    @Before
    fun setUp() {
        server = MockWebServer().apply { start() }
        api = NotesApi(ApiClient(OkHttpClient(), connection(), dispatchers))
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    @Test
    fun `the inbox asks for as many changes as the server will give, not a fixed hundred`() = runTest {
        server.enqueue(MockResponse().setResponseCode(200).setBody(Fixtures.load("inbox_changes")))
        assertTrue(api.pendingChanges() is AppResult.Success)
        val request = server.takeRequest()
        assertEquals("/api/v1/changes", request.requestUrl!!.encodedPath)
        assertEquals("pending", request.requestUrl!!.queryParameter("review"))
        assertEquals("500", request.requestUrl!!.queryParameter("limit"))
    }

    @Test
    fun `an item's history and the activity feed read the same change log`() = runTest {
        server.enqueue(MockResponse().setResponseCode(200).setBody(Fixtures.load("item_history")))
        server.enqueue(MockResponse().setResponseCode(200).setBody(Fixtures.load("activity_feed")))
        assertTrue(api.itemHistory("01ITEM") is AppResult.Success)
        assertTrue(api.activity() is AppResult.Success)
        val history = server.takeRequest().requestUrl!!
        val activity = server.takeRequest().requestUrl!!
        assertEquals("/api/v1/changes", history.encodedPath)
        assertEquals("01ITEM", history.queryParameter("item_id"))
        assertEquals("/api/v1/changes", activity.encodedPath)
        assertEquals("30", activity.queryParameter("days"))
    }

    @Test
    fun `the archive asks for archived items too, newest first, and follows the cursor`() = runTest {
        server.enqueue(MockResponse().setBody("""{"items":[],"next_cursor":null}"""))
        assertTrue(api.archive.archived("c2") is AppResult.Success)
        val url = server.takeRequest().requestUrl!!
        assertEquals("true", url.queryParameter("include_archived"))
        assertEquals("c2", url.queryParameter("cursor"))
        assertEquals("500", url.queryParameter("limit"))
        assertEquals("updated", url.queryParameter("order_by"))
    }

    @Test
    fun `search is a GET that carries the text in the address`() = runTest {
        server.enqueue(MockResponse().setBody("""{"items":[],"next_cursor":null}"""))
        assertTrue(api.search("check B") is AppResult.Success)
        val request = server.takeRequest()
        assertEquals("GET", request.method)
        assertEquals("/api/v1/queries/search", request.requestUrl!!.encodedPath)
        assertEquals("check B", request.requestUrl!!.queryParameter("q"))
        assertEquals("true", request.requestUrl!!.queryParameter("compact"))
    }

    @Test
    fun `projects are a GET that pages by limit and cursor`() = runTest {
        server.enqueue(MockResponse().setBody("""{"items":[],"total":0,"next_cursor":null}"""))
        assertTrue(api.projects() is AppResult.Success)
        val request = server.takeRequest()
        assertEquals("GET", request.method)
        assertEquals("/api/v1/projects", request.requestUrl!!.encodedPath)
        assertEquals("500", request.requestUrl!!.queryParameter("limit"))
        assertEquals(null, request.requestUrl!!.queryParameter("cursor"))
    }

    @Test
    fun `tags are a GET that pages by cursor`() = runTest {
        server.enqueue(MockResponse().setBody("""{"items":[],"total":0,"next_cursor":null}"""))
        assertTrue(api.tags() is AppResult.Success)
        val request = server.takeRequest()
        assertEquals("GET", request.method)
        assertEquals("/api/v1/tags", request.requestUrl!!.encodedPath)
        assertEquals(null, request.requestUrl!!.queryParameter("cursor"))
    }

    @Test
    fun `the first archive page sends no cursor`() = runTest {
        server.enqueue(MockResponse().setBody("""{"items":[],"next_cursor":null}"""))
        api.archive.archived()
        assertEquals(null, server.takeRequest().requestUrl!!.queryParameter("cursor"))
    }

    @Test
    fun `a tag repeated by overlapping pages is listed once`() = runTest {
        server.enqueue(
            MockResponse().setBody("""{"items":[{"id":"ta","name":"a"},{"id":"tb","name":"b"}],"next_cursor":"c2"}""")
        )
        server.enqueue(
            MockResponse().setBody("""{"items":[{"id":"tb","name":"b"},{"id":"tc","name":"c"}],"next_cursor":null}""")
        )
        assertEquals(listOf("a", "b", "c"), (api.tags() as AppResult.Success).value.tags.map { it.name })
    }

    @Test
    fun `an empty search reads the spelling the server suggests`() = runTest {
        server.enqueue(MockResponse().setBody("""{"items":[],"did_you_mean":"osprey","did_you_mean_count":2}"""))
        val page = (api.search("ospray") as AppResult.Success).value
        assertEquals("osprey", page.didYouMean)
        assertEquals(2, page.didYouMeanCount)
    }

    @Test
    fun `an empty search reads how many matches the lists hide`() = runTest {
        server.enqueue(MockResponse().setBody("""{"items":[],"limit":20,"next_cursor":null,"hidden_matches":3}"""))
        assertEquals(3, (api.search("osprey") as AppResult.Success).value.hiddenMatches)
    }

    @Test
    fun `the first archive page asks for the total, so emptying it names every item`() = runTest {
        server.enqueue(MockResponse().setBody("""{"items":[],"total":0,"next_cursor":null}"""))
        server.enqueue(MockResponse().setBody("""{"items":[],"next_cursor":null}"""))
        api.archive.archived()
        api.archive.archived(cursor = "c2")
        assertEquals("true", server.takeRequest().requestUrl?.queryParameter("with_total"))
        assertEquals(null, server.takeRequest().requestUrl?.queryParameter("with_total"))
    }

    @Test
    fun `archived projects past the first page are still read`() = runTest {
        val projects = ProjectsApi(ApiClient(OkHttpClient(), connection(), dispatchers))
        server.enqueue(MockResponse().setBody("""{"items":[${project("1")}],"next_cursor":"c1"}"""))
        server.enqueue(MockResponse().setBody("""{"items":[${archived("2")}],"next_cursor":null}"""))
        val listed = (projects.withArchived() as AppResult.Success).value.projects
        assertEquals(listOf("1", "2"), listed.map { it.id })
        assertEquals("true", server.takeRequest().requestUrl?.queryParameter("include_archived"))
        val second = server.takeRequest().requestUrl
        assertEquals("c1", second?.queryParameter("cursor"))
        assertEquals("true", second?.queryParameter("include_archived"))
    }

    private fun archived(id: String) =
        """{"id":"$id","name":"P$id","archived":true,"created_at":"x","updated_at":"x"}"""

    @Test
    fun `a project repeated by overlapping pages is listed once`() = runTest {
        server.enqueue(MockResponse().setBody("""{"items":[${project("1")},${project("2")}],"next_cursor":"c1"}"""))
        server.enqueue(MockResponse().setBody("""{"items":[${project("2")},${project("3")}]}"""))
        assertEquals(listOf("1", "2", "3"), (api.projects() as AppResult.Success).value.projects.map { it.id })
    }

    @Test
    fun `Today's lists and extras come from one request`() = runTest {
        server.enqueue(MockResponse().setBody(Fixtures.load("today_view")))
        val answer = (api.today() as AppResult.Success).value
        assertEquals(1, server.requestCount)
        assertTrue(answer.lists.date.isNotBlank())
        assertTrue(answer.extras.byProject.isNotEmpty() || answer.extras.recent.isNotEmpty())
    }

    @Test
    fun `a Today answer that is not an object is a bad answer`() = runTest {
        server.enqueue(MockResponse().setBody("[]"))
        assertTrue(api.today() is AppResult.Failure)
    }

    private fun project(id: String) =
        """{"id":"$id","name":"P$id","created_at":"x","updated_at":"x"}"""

    @Test
    fun `projects are read page after page until the server stops naming a next cursor`() = runTest {
        server.enqueue(
            MockResponse().setBody("""{"items":[${project("1")},${project("2")}],"total":3,"next_cursor":"c2"}""")
        )
        server.enqueue(MockResponse().setBody("""{"items":[${project("3")}],"total":3,"next_cursor":null}"""))
        val all = (api.projects() as AppResult.Success).value
        assertEquals(listOf("1", "2", "3"), all.projects.map { it.id })
        assertEquals(null, server.takeRequest().requestUrl!!.queryParameter("cursor"))
        assertEquals("c2", server.takeRequest().requestUrl!!.queryParameter("cursor"))
        assertEquals(2, server.requestCount)
    }

    @Test
    fun `a single page of projects is one request`() = runTest {
        server.enqueue(MockResponse().setBody("""{"items":[${project("1")}],"total":1}"""))
        assertEquals(1, (api.projects() as AppResult.Success).value.projects.size)
        assertEquals(1, server.requestCount)
    }

    @Test
    fun `tags are read past the first page`() = runTest {
        server.enqueue(
            MockResponse().setBody("""{"items":[{"id":"ta","name":"a","item_count":3}],"total":2,"next_cursor":"t1"}""")
        )
        server.enqueue(MockResponse().setBody("""{"items":[{"id":"tb","name":"b","item_count":1}],"total":2}"""))
        assertEquals(listOf("a", "b"), (api.tags() as AppResult.Success).value.tags.map { it.name })
        server.takeRequest()
        assertEquals("t1", server.takeRequest().requestUrl!!.queryParameter("cursor"))
    }

    @Test
    fun `a failure on a later page is reported, not hidden behind the first page`() = runTest {
        server.enqueue(MockResponse().setBody("""{"items":[${project("1")}],"total":2,"next_cursor":"c1"}"""))
        server.enqueue(MockResponse().setResponseCode(500).setBody("{}"))
        assertTrue(api.projects() is AppResult.Failure)
    }

    @Test
    fun `the inbox page size matches the server's ceiling`() {
        assertEquals(500, NotesApi.REVIEW_PAGE)
    }
}
