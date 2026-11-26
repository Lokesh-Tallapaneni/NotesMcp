package app.notesmcp.android.data.repository

import app.notesmcp.android.FakeConnectivity
import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Connection
import app.notesmcp.android.data.remote.FileApi
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.runBlocking
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okio.Buffer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class AttachmentFilesTest {
    @get:Rule
    val tmp = TemporaryFolder()
    private lateinit var server: MockWebServer
    private lateinit var files: AttachmentFiles

    private val dispatchers = object : AppDispatchers {
        override val main: CoroutineDispatcher = Dispatchers.Unconfined
        override val io: CoroutineDispatcher = Dispatchers.IO
        override val default: CoroutineDispatcher = Dispatchers.Default
    }

    @Before
    fun setUp() {
        server = MockWebServer().apply { start() }
        val connection = object : Connection {
            override fun baseUrl(): String? = server.url("/").toString()

            override fun apiKey(): String? = "nmcp_abc.secret"
        }
        val api = FileApi(ApiClient(OkHttpClient(), connection, dispatchers))
        files = AttachmentFiles(api, FakeConnectivity(), tmp.newFolder())
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    @Test
    fun `the same picture loaded twice at once is kept by both loads`() {
        val bytes = ByteArray(200_000) { 7 }
        repeat(2) {
            val body = MockResponse().setBody(Buffer().write(bytes)).throttleBody(50_000, 100, TimeUnit.MILLISECONDS)
            server.enqueue(body)
        }
        val results = runBlocking {
            List(2) { async(Dispatchers.IO) { files.noteImage("https://example.com/y.png") } }.awaitAll()
        }
        assertTrue(results.all { it is AppResult.Success })
        assertEquals(bytes.size.toLong(), (results[0] as AppResult.Success).value.length())
    }

    @Test
    fun `two different addresses never share a cached picture`() {
        server.enqueue(MockResponse().setBody("FIRST"))
        server.enqueue(MockResponse().setBody("SECOND"))
        val first = runBlocking { files.noteImage("Aa") } as AppResult.Success
        val second = runBlocking { files.noteImage("BB") } as AppResult.Success
        assertEquals("FIRST", first.value.readText())
        assertEquals("SECOND", second.value.readText())
        assertEquals(2, server.requestCount)
    }

    @Test
    fun `a picture already cached is not fetched again`() {
        server.enqueue(MockResponse().setBody("ONE"))
        runBlocking { files.noteImage("https://example.com/y.png") }
        runBlocking { files.noteImage("https://example.com/y.png") }
        assertEquals(1, server.requestCount)
    }
}
