package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import java.time.Instant
import java.util.concurrent.Executors
import kotlinx.coroutines.asCoroutineDispatcher
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class DispatchedResourceTest {
    private val executor = Executors.newSingleThreadExecutor { Thread(it, "resource-work") }
    private val work = executor.asCoroutineDispatcher()

    @After
    fun tearDown() = executor.shutdown()

    /** Records the thread each step ran on, as a large saved answer would be decoded there. */
    private class Recording : Resource<String> {
        var readOn = ""
        var refreshedOn = ""

        override fun observe(): Flow<Cached<String>?> = flow {
            readOn = Thread.currentThread().name
            emit(Cached("saved", Instant.EPOCH))
        }

        override suspend fun refresh(): AppResult<Unit> {
            refreshedOn = Thread.currentThread().name
            return AppResult.Success(Unit)
        }
    }

    @Test
    fun `reading a saved answer happens on the work dispatcher, not the caller's thread`() = runBlocking {
        val inner = Recording()
        assertEquals("saved", DispatchedResource(inner, work).observe().first()?.value)
        assertTrue(inner.readOn, inner.readOn.startsWith("resource-work"))
    }

    @Test
    fun `fetching and saving happen on the work dispatcher`() = runBlocking {
        val inner = Recording()
        assertEquals(AppResult.Success(Unit), DispatchedResource(inner, work).refresh())
        assertTrue(inner.refreshedOn, inner.refreshedOn.startsWith("resource-work"))
    }
}
