package app.notesmcp.android.data.remote

import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.errorOrNull
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.test.runTest
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class HttpClientFactoryTest {
    private lateinit var origin: MockWebServer
    private lateinit var elsewhere: MockWebServer

    private val dispatchers = object : AppDispatchers {
        override val main: CoroutineDispatcher = Dispatchers.Unconfined
        override val io: CoroutineDispatcher = Dispatchers.Unconfined
        override val default: CoroutineDispatcher = Dispatchers.Unconfined
    }

    @Before
    fun setUp() {
        origin = MockWebServer().apply { start() }
        elsewhere = MockWebServer().apply { start() }
    }

    @After
    fun tearDown() {
        origin.shutdown()
        elsewhere.shutdown()
    }

    private fun api(): NotesApi {
        val connection = object : Connection {
            override fun baseUrl(): String = origin.url("/").toString()

            override fun apiKey(): String = "nmcp_abc.secret"
        }
        return NotesApi(ApiClient(createHttpClient(), connection, dispatchers))
    }

    @Test
    fun `a redirect is not followed so the key never reaches another host`() = runTest {
        origin.enqueue(MockResponse().setResponseCode(302).addHeader("Location", elsewhere.url("/api/v1/health")))
        val result = api().apiHealth()
        assertTrue(result is AppResult.Failure)
        assertNotNull(result.errorOrNull())
        assertEquals(1, origin.requestCount)
        assertEquals("nothing is sent to the redirect target", 0, elsewhere.requestCount)
    }

    @Test
    fun `an ordinary answer is still read`() = runTest {
        origin.enqueue(MockResponse().setResponseCode(200).setBody(Fixtures.load("health_api")))
        assertTrue(api().apiHealth() is AppResult.Success)
        assertEquals(0, elsewhere.requestCount)
    }
}
