package app.notesmcp.android.data.remote

import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.errorOrNull
import app.notesmcp.android.core.result.getOrNull
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.test.runTest
import okhttp3.OkHttpClient
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Test

/**
 * Runs the real client against a live test server. Skipped unless these are set (see tools/test-server.sh creds):
 * NOTESMCP_CONTRACT_URL, NOTESMCP_CONTRACT_KEY (write), NOTESMCP_CONTRACT_REVOKED_KEY. The server must run with
 * NOTESMCP_REQUIRE_AUTH=1 so keyless loopback requests are refused.
 */
class ContractTest {
    private val url = System.getenv("NOTESMCP_CONTRACT_URL")
    private val key = System.getenv("NOTESMCP_CONTRACT_KEY")
    private val revoked = System.getenv("NOTESMCP_CONTRACT_REVOKED_KEY")

    private val dispatchers = object : AppDispatchers {
        override val main: CoroutineDispatcher = Dispatchers.Unconfined
        override val io: CoroutineDispatcher = Dispatchers.IO
        override val default: CoroutineDispatcher = Dispatchers.Default
    }

    @Before
    fun requireServer() {
        assumeTrue("contract server not configured", !url.isNullOrBlank() && !key.isNullOrBlank())
    }

    private fun api(apiKey: String?) = NotesApi(
        ApiClient(
            OkHttpClient(),
            object : Connection {
                override fun baseUrl(): String? = url

                override fun apiKey(): String? = apiKey
            },
            dispatchers
        )
    )

    @Test
    fun `health answers without a key`() = runTest {
        assertEquals("ok", api(null).health().getOrNull()?.status)
    }

    @Test
    fun `the write key is accepted and identified`() = runTest {
        val who = api(key).whoami().getOrNull()
        assertNotNull(who)
        assertTrue(who!!.prefix.isNotBlank())
    }

    @Test
    fun `no key is refused even from loopback`() = runTest {
        assertEquals(AppError.Unauthorized, api(null).whoami().errorOrNull())
    }

    @Test
    fun `a revoked key is refused`() = runTest {
        assumeTrue("no revoked key given", !revoked.isNullOrBlank())
        assertEquals(AppError.Unauthorized, api(revoked).whoami().errorOrNull())
    }

    @Test
    fun `every read endpoint parses a real response`() = runTest {
        val client = api(key)
        assertNotNull(client.navCounts().getOrNull())
        assertNotNull(client.today().getOrNull())
        assertNotNull(client.tasks(includeDone = true).getOrNull())
        assertNotNull(client.projects().getOrNull())
        assertNotNull(client.tags().getOrNull())
        assertNotNull(client.sources().getOrNull())
    }

    @Test
    fun `paging follows the cursor to the end`() = runTest {
        val client = api(key)
        val first = client.findItems(limit = 5).getOrNull()
        assertNotNull(first)
        assertNotNull(first!!.nextCursor)
        val second = client.findItems(cursor = first.nextCursor, limit = 5).getOrNull()
        assertNotNull(second)
        assertTrue(second!!.items.map { it.id }.intersect(first.items.map { it.id }.toSet()).isEmpty())
    }
}
