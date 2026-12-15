package app.notesmcp.android.data.repository

import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.settings.Palette
import app.notesmcp.android.core.settings.PaletteStore
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.AppearanceApi
import app.notesmcp.android.data.remote.Connection
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.runTest
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class AppearanceRepositoryTest {
    private class MemoryStore(start: Palette) : PaletteStore {
        val seen = mutableListOf<Palette>()
        override val palette = MutableStateFlow(start)

        override fun setPalette(palette: Palette) {
            seen += palette
            this.palette.value = palette
        }
    }

    private lateinit var server: MockWebServer
    private lateinit var store: MemoryStore
    private lateinit var repository: AppearanceRepository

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
        store = MemoryStore(Palette.PAPER)
        val api = AppearanceApi(ApiClient(OkHttpClient(), connection, dispatchers))
        repository = AppearanceRepository(api, store, CoroutineScope(SupervisorJob() + Dispatchers.IO))
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    @Test
    fun `a palette picked on the web becomes the phone's copy`() = runTest {
        server.enqueue(MockResponse().setBody("""{"palette":"console"}"""))
        assertEquals(AppResult.Success(Palette.CONSOLE), repository.refresh())
        assertEquals(Palette.CONSOLE, repository.palette.value)
        assertEquals("/api/v1/settings/appearance", server.takeRequest().requestUrl!!.encodedPath)
    }

    @Test
    fun `a palette this app does not know draws in Graphite`() = runTest {
        server.enqueue(MockResponse().setBody("""{"palette":"neon"}"""))
        repository.refresh()
        assertEquals(Palette.GRAPHITE, repository.palette.value)
    }

    @Test
    fun `when the server cannot be reached the app keeps the palette it has`() = runTest {
        server.shutdown()
        assertTrue(repository.refresh() is AppResult.Failure)
        assertEquals(Palette.PAPER, repository.palette.value)
        assertTrue(store.seen.isEmpty())
    }

    @Test
    fun `choosing shows the palette at once, then saves it on the server`() = runTest {
        server.enqueue(MockResponse().setBody("""{"palette":"console"}"""))
        assertTrue(repository.choose(Palette.CONSOLE) is AppResult.Success)
        assertEquals(listOf(Palette.CONSOLE), store.seen)
        val request = server.takeRequest()
        assertEquals("PUT", request.method)
        assertEquals("""{"palette":"console"}""", request.body.readUtf8())
    }

    @Test
    fun `a refresh that answers after a choice does not put the old palette back`() = runTest {
        server.enqueue(MockResponse().setBody("""{"palette":"graphite"}""").setBodyDelay(500, TimeUnit.MILLISECONDS))
        server.enqueue(MockResponse().setBody("""{"palette":"console"}"""))
        val refreshing = async(Dispatchers.IO) { repository.refresh() }
        assertEquals("GET", server.takeRequest().method)
        assertTrue(repository.choose(Palette.CONSOLE) is AppResult.Success)
        refreshing.await()
        assertEquals(Palette.CONSOLE, repository.palette.value)
    }

    @Test
    fun `a refused save puts the previous palette back`() = runTest {
        server.enqueue(MockResponse().setResponseCode(403).setBody("""{"error":"forbidden","needed_scope":"write"}"""))
        assertTrue(repository.choose(Palette.CONSOLE) is AppResult.Failure)
        assertEquals(listOf(Palette.CONSOLE, Palette.PAPER), store.seen)
        assertEquals(Palette.PAPER, repository.palette.value)
    }

    @Test
    fun `two refused saves in a row leave the palette the server holds`() = runTest {
        server.enqueue(MockResponse().setResponseCode(503).setHeadersDelay(200, TimeUnit.MILLISECONDS))
        server.enqueue(MockResponse().setResponseCode(503).setHeadersDelay(200, TimeUnit.MILLISECONDS))
        val first = async(Dispatchers.IO) { repository.choose(Palette.CONSOLE) }
        Thread.sleep(100)
        val second = async(Dispatchers.IO) { repository.choose(Palette.GRAPHITE) }
        assertTrue(first.await() is AppResult.Failure && second.await() is AppResult.Failure)
        assertEquals(Palette.PAPER, repository.palette.value)
    }

    @Test
    fun `closing the picker mid-save still stores the palette`() = runTest {
        server.enqueue(MockResponse().setResponseCode(503).setHeadersDelay(300, TimeUnit.MILLISECONDS))
        val picker = launch(Dispatchers.IO) { repository.choose(Palette.CONSOLE) }
        Thread.sleep(100)
        picker.cancelAndJoin()
        // The save went on after the picker closed: its refusal puts the saved palette back.
        val deadline = System.currentTimeMillis() + 3_000
        while (repository.palette.value != Palette.PAPER && System.currentTimeMillis() < deadline) Thread.sleep(20)
        assertEquals(Palette.PAPER, repository.palette.value)
    }

    @Test
    fun `a refresh during a save does not bring back the old palette`() = runTest {
        server.enqueue(MockResponse().setBody("""{"palette":"console"}""").setHeadersDelay(400, TimeUnit.MILLISECONDS))
        server.enqueue(MockResponse().setBody("""{"palette":"paper"}"""))
        val saving = async(Dispatchers.IO) { repository.choose(Palette.CONSOLE) }
        Thread.sleep(100)
        repository.refresh()
        assertEquals(Palette.CONSOLE, repository.palette.value)
        saving.await()
        assertEquals(Palette.CONSOLE, repository.palette.value)
    }
}
