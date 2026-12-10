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

class RecordsApiTest {
    private lateinit var server: MockWebServer
    private lateinit var api: RecordsApi

    private val dispatchers = object : AppDispatchers {
        override val main: CoroutineDispatcher = Dispatchers.Unconfined
        override val io: CoroutineDispatcher = Dispatchers.Unconfined
        override val default: CoroutineDispatcher = Dispatchers.Unconfined
    }

    @Before
    fun setUp() {
        server = MockWebServer().apply { start() }
        val connection = object : Connection {
            override fun baseUrl(): String = server.url("/").toString()

            override fun apiKey(): String = "nmcp_abc.secret"
        }
        api = RecordsApi(ApiClient(OkHttpClient(), connection, dispatchers))
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    @Test
    fun `the overview reads every project's record types in one call`() = runTest {
        server.enqueue(MockResponse().setBody("""{"projects":[]}"""))
        assertTrue(api.overview() is AppResult.Success)
        assertEquals("/api/ui/record-types/overview", server.takeRequest().requestUrl!!.encodedPath)
    }

    @Test
    fun `a type's rows are asked for by project and type name at the largest page`() = runTest {
        server.enqueue(MockResponse().setBody("""{"total":0,"next_cursor":null,"items":[]}"""))
        assertTrue(api.rows("p1", "Job board") is AppResult.Success)
        val request = server.takeRequest()
        assertEquals("/api/v1/records/find", request.requestUrl!!.encodedPath)
        val body = request.body.readUtf8()
        assertTrue(body, body.contains("\"project_id\":\"p1\""))
        assertTrue(body, body.contains("\"type_name\":\"Job board\""))
        assertTrue(body, body.contains("\"limit\":100"))
        // Long summary fields must shrink the page, not turn it into a page_too_large error.
        assertTrue(body, body.contains("\"fit\":true"))
    }

    @Test
    fun `a sorted, filtered next page sends its order, conditions and cursor`() = runTest {
        server.enqueue(MockResponse().setBody("""{"total":0,"next_cursor":null,"items":[]}"""))
        val filters = listOf(Triple("stage", "eq", "Won"), Triple("amount", "gt", 10000.0), Triple("open", "eq", true))
        assertTrue(
            api.rows("p1", "Deal", "amount", descending = true, filters = filters, cursor = "c2") is AppResult.Success
        )
        val body = server.takeRequest().body.readUtf8()
        assertTrue(body, body.contains("\"order_by\":\"amount\",\"order\":\"desc\""))
        assertTrue(body, body.contains("\"cursor\":\"c2\""))
        assertTrue(body, body.contains("{\"field\":\"stage\",\"op\":\"eq\",\"value\":\"Won\"}"))
        assertTrue(body, body.contains("{\"field\":\"amount\",\"op\":\"gt\",\"value\":10000.0}"))
        assertTrue(body, body.contains("{\"field\":\"open\",\"op\":\"eq\",\"value\":true}"))
    }

    @Test
    fun `one record is read by id`() = runTest {
        server.enqueue(
            MockResponse().setBody(
                """{"id":"r1","project":{"id":"p","name":"P"},"type":{"name":"T","fields":[]},
                  "title":"x","record":{"id":"r1"}}"""
            )
        )
        assertTrue(api.page("r1") is AppResult.Success)
        assertEquals("/api/v1/records/r1", server.takeRequest().requestUrl!!.encodedPath)
    }

    @Test
    fun `a search sends the words as the q parameter`() = runTest {
        server.enqueue(MockResponse().setBody("""{"total":0,"next_cursor":null,"items":[]}"""))
        assertTrue(api.search("back end") is AppResult.Success)
        val url = server.takeRequest().requestUrl!!
        assertEquals("/api/v1/record-search", url.encodedPath)
        assertEquals("back end", url.queryParameter("q"))
    }

    @Test
    fun `a write sends the project, type, values and the record being edited, and nulls clear a field`() = runTest {
        server.enqueue(
            MockResponse().setBody("""{"record":{"id":"r1","title":"Backend"},"created":false,"violations":[]}""")
        )
        val values = mapOf("title" to "Backend", "salary" to 5L, "tags" to listOf("a"), "notes" to null)
        val result = api.write("p1", "Job", values, recordId = "r1")
        assertTrue(result is AppResult.Success)
        val request = server.takeRequest()
        assertEquals("POST", request.method)
        assertEquals("/api/v1/records", request.requestUrl!!.encodedPath)
        val body = request.body.readUtf8()
        assertTrue(body, body.contains("\"project_id\":\"p1\""))
        assertTrue(body, body.contains("\"type_name\":\"Job\""))
        assertTrue(body, body.contains("\"record_id\":\"r1\""))
        assertTrue(body, body.contains("\"salary\":5"))
        assertTrue(body, body.contains("\"tags\":[\"a\"]"))
        assertTrue(body, body.contains("\"notes\":null"))
    }

    @Test
    fun `a new record sends no record id`() = runTest {
        server.enqueue(MockResponse().setBody("""{"record":{"id":"r2"},"created":true,"violations":[]}"""))
        api.write("p1", "Job", mapOf("title" to "x"), recordId = null)
        assertTrue(!server.takeRequest().body.readUtf8().contains("record_id"))
    }

    @Test
    fun `a rejected write answers with every rule it broke`() = runTest {
        server.enqueue(
            MockResponse().setResponseCode(422).setBody(
                """{"code":"record_invalid","message":"x","details":{"errors":[{"path":"title","rule":"required"}]}}"""
            )
        )
        val result = api.write("p1", "Job", emptyMap(), recordId = null) as AppResult.Failure
        assertTrue(result.error is app.notesmcp.android.core.result.AppError.RecordRejected)
    }

    @Test
    fun `picking a record searches one type by text and asks for a few rows`() = runTest {
        server.enqueue(MockResponse().setBody("""{"total":0,"next_cursor":null,"items":[]}"""))
        assertTrue(api.pick("p1", "Company", "goo") is AppResult.Success)
        val body = server.takeRequest().body.readUtf8()
        assertTrue(body, body.contains("\"type_name\":\"Company\""))
        assertTrue(body, body.contains("\"q\":\"goo\""))
        assertTrue(body, body.contains("\"limit\":8"))
        assertTrue(body, body.contains("\"fit\":true"))
    }
}
