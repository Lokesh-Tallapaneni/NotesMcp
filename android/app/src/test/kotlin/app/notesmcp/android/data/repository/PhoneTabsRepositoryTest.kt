package app.notesmcp.android.data.repository

import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.settings.PhoneTabs
import app.notesmcp.android.core.settings.PhoneTabsStore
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

class PhoneTabsRepositoryTest {
    private class MemoryStore : PhoneTabsStore {
        val seen = mutableListOf<List<String>>()
        override val phoneTabs = MutableStateFlow(PhoneTabs.DEFAULT)

        override fun setPhoneTabs(tabs: List<String>) {
            seen += tabs
            phoneTabs.value = tabs
        }
    }

    private lateinit var server: MockWebServer
    private lateinit var store: MemoryStore
    private lateinit var repository: PhoneTabsRepository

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
        store = MemoryStore()
        val api = AppearanceApi(ApiClient(OkHttpClient(), connection, dispatchers))
        repository = PhoneTabsRepository(api, store, CoroutineScope(SupervisorJob() + Dispatchers.IO))
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    @Test
    fun `tabs picked on the web become the phone's copy`() = runTest {
        server.enqueue(MockResponse().setBody("""{"tabs":["today","review"]}"""))
        assertEquals(AppResult.Success(listOf("today", "review")), repository.refresh())
        assertEquals(listOf("today", "review"), repository.tabs.value)
        assertEquals("/api/v1/settings/phone-tabs", server.takeRequest().requestUrl!!.encodedPath)
    }

    @Test
    fun `when the server cannot be reached the bar keeps the tabs it has`() = runTest {
        server.shutdown()
        assertTrue(repository.refresh() is AppResult.Failure)
        assertEquals(PhoneTabs.DEFAULT, repository.tabs.value)
        assertTrue(store.seen.isEmpty())
    }

    @Test
    fun `choosing shows the tabs at once, then keeps the server's order`() = runTest {
        server.enqueue(MockResponse().setBody("""{"tabs":["today","upcoming"]}"""))
        assertTrue(repository.choose(listOf("upcoming", "today")) is AppResult.Success)
        assertEquals(listOf(listOf("upcoming", "today"), listOf("today", "upcoming")), store.seen)
        val request = server.takeRequest()
        assertEquals("PUT", request.method)
        assertEquals("""{"tabs":["upcoming","today"]}""", request.body.readUtf8())
    }

    @Test
    fun `a refused save puts the previous tabs back`() = runTest {
        server.enqueue(MockResponse().setResponseCode(403).setBody("""{"error":"forbidden","needed_scope":"write"}"""))
        assertTrue(repository.choose(listOf("today")) is AppResult.Failure)
        assertEquals(PhoneTabs.DEFAULT, repository.tabs.value)
    }

    @Test
    fun `two refused saves in a row leave the tabs the server holds`() = runTest {
        server.enqueue(MockResponse().setResponseCode(503).setHeadersDelay(200, TimeUnit.MILLISECONDS))
        server.enqueue(MockResponse().setResponseCode(503).setHeadersDelay(200, TimeUnit.MILLISECONDS))
        val first = async(Dispatchers.IO) { repository.choose(listOf("today", "inbox")) }
        Thread.sleep(100)
        val second = async(Dispatchers.IO) { repository.choose(listOf("today")) }
        assertTrue(first.await() is AppResult.Failure && second.await() is AppResult.Failure)
        // Neither choice was stored, so the bar goes back to the server's tabs, not to the first choice.
        assertEquals(PhoneTabs.DEFAULT, repository.tabs.value)
    }

    @Test
    fun `a save waits for the one before it`() = runTest {
        val slow = MockResponse().setBody("""{"tabs":["today","inbox"]}""")
        server.enqueue(slow.setHeadersDelay(400, TimeUnit.MILLISECONDS))
        server.enqueue(MockResponse().setBody("""{"tabs":["today"]}"""))
        val first = async(Dispatchers.IO) { repository.choose(listOf("today", "inbox")) }
        Thread.sleep(100)
        val second = async(Dispatchers.IO) { repository.choose(listOf("today")) }
        Thread.sleep(150)
        // Sent together, the later choice could be stored first and then replaced by the earlier one.
        assertEquals(1, server.requestCount)
        first.await()
        second.await()
        assertEquals(listOf("today"), repository.tabs.value)
    }

    @Test
    fun `closing the picker mid-save still stores the choice and takes the server's order`() = runTest {
        server.enqueue(
            MockResponse().setBody("""{"tabs":["today","upcoming"]}""").setHeadersDelay(300, TimeUnit.MILLISECONDS)
        )
        val picker = launch(Dispatchers.IO) { repository.choose(listOf("upcoming", "today")) }
        Thread.sleep(100)
        picker.cancelAndJoin()
        val deadline = System.currentTimeMillis() + 3_000
        while (repository.tabs.value != listOf("today", "upcoming") && System.currentTimeMillis() < deadline) {
            Thread.sleep(20)
        }
        assertEquals(listOf("today", "upcoming"), repository.tabs.value)
    }

    @Test
    fun `a refresh during a save does not bring back the old tabs`() = runTest {
        server.enqueue(MockResponse().setBody("""{"tabs":["inbox"]}""").setHeadersDelay(400, TimeUnit.MILLISECONDS))
        server.enqueue(MockResponse().setBody("""{"tabs":["today"]}"""))
        val saving = async(Dispatchers.IO) { repository.choose(listOf("inbox")) }
        Thread.sleep(100)
        repository.refresh()
        // The server's answer was read before the save landed: it must not replace the choice.
        assertEquals(listOf("inbox"), repository.tabs.value)
        saving.await()
        assertEquals(listOf("inbox"), repository.tabs.value)
    }
}
