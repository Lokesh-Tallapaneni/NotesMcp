package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.local.SnapshotDao
import app.notesmcp.android.data.local.SnapshotEntity
import java.time.Instant
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.launchIn
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

@Serializable
private data class Thing(val name: String)

private class FakeSnapshots : SnapshotDao {
    val rows = MutableStateFlow<Map<String, SnapshotEntity>>(emptyMap())

    override fun observe(cacheKey: String): Flow<SnapshotEntity?> = rows.map { it[cacheKey] }

    override suspend fun save(row: SnapshotEntity) {
        rows.value = rows.value + (row.cacheKey to row)
    }

    override suspend fun delete(cacheKey: String) {
        rows.value = rows.value - cacheKey
    }

    override suspend fun trimItemSnapshots() = Unit
}

@OptIn(ExperimentalCoroutinesApi::class)
class CachedResourceTest {
    private val snapshots = FakeSnapshots()
    private val clock = AppClock { Instant.parse("2026-11-15T10:00:00Z") }

    private fun resource(
        reply: () -> AppResult<Thing>,
        forgetWhenGone: Boolean
    ) = CachedResource("item:1", Thing.serializer(), snapshots, Json, clock, { reply() }, { it.name }, forgetWhenGone)

    /** A resource whose saved answer is "saved" and whose next refresh answers [then]. */
    private suspend fun seed(forgetWhenGone: Boolean, then: AppResult<Thing>): CachedResource<Thing, String> {
        var next: AppResult<Thing> = AppResult.Success(Thing("saved"))
        val r = resource({ next }, forgetWhenGone)
        r.refresh()
        next = then
        return r
    }

    @Test
    fun `an item the server no longer has is forgotten`() = runTest {
        val r = seed(forgetWhenGone = true, then = AppResult.Failure(AppError.NotFound))
        assertEquals(AppResult.Failure(AppError.NotFound), r.refresh())
        assertNull(snapshots.rows.value["item:1"])
    }

    @Test
    fun `a list the server answers not found for keeps its saved answer`() = runTest {
        val r = seed(forgetWhenGone = false, then = AppResult.Failure(AppError.NotFound))
        r.refresh()
        assertNotNull(snapshots.rows.value["item:1"])
    }

    @Test
    fun `being offline never forgets an item`() = runTest {
        val r = seed(forgetWhenGone = true, then = AppResult.Failure(AppError.Offline))
        assertEquals(AppResult.Failure(AppError.Offline), r.refresh())
        assertNotNull(snapshots.rows.value["item:1"])
    }

    @Test
    fun `a server error never forgets an item`() = runTest {
        val r = seed(forgetWhenGone = true, then = AppResult.Failure(AppError.ServerTrouble(500)))
        r.refresh()
        assertNotNull(snapshots.rows.value["item:1"])
    }

    @Test
    fun `a good answer replaces the saved one`() = runTest {
        val r = seed(forgetWhenGone = true, then = AppResult.Success(Thing("newer")))
        r.refresh()
        assertEquals("newer", r.observe().first()?.value)
    }

    @Test
    fun `saving another answer does not decode this one again`() = runTest {
        var decodes = 0
        val watched = CachedResource(
            "today",
            Thing.serializer(),
            snapshots,
            Json,
            clock,
            { AppResult.Success(Thing("plan")) },
            {
                decodes++
                it.name
            }
        )
        val other =
            CachedResource("counts", Thing.serializer(), snapshots, Json, clock, {
                AppResult.Success(Thing("n"))
            }, { it.name })
        watched.refresh()
        val watching = watched.observe().launchIn(backgroundScope)
        runCurrent()
        val before = decodes
        repeat(3) {
            other.refresh()
            runCurrent()
        }
        assertEquals(before, decodes)
        watching.cancel()
    }
}
