package app.notesmcp.android.data.repository

import app.notesmcp.android.core.dispatchers.SingleFlight
import app.notesmcp.android.core.logging.AppLog
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.local.SnapshotDao
import app.notesmcp.android.data.local.SnapshotEntity
import java.time.Instant
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.withContext
import kotlinx.serialization.KSerializer
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json

/** A value as it was last saved from the server, with the time it was saved. */
data class Cached<out D>(val value: D, val fetchedAt: Instant)

/**
 * Runs a resource's reading and saving on [work] instead of the caller's thread. A saved answer can be a megabyte
 * of JSON (a thousand notes, the whole dependency graph); decoding or encoding it on the main thread stalls frames.
 */
class DispatchedResource<D>(private val inner: Resource<D>, private val work: CoroutineDispatcher) : Resource<D> {
    override fun observe(): Flow<Cached<D>?> = inner.observe().flowOn(work)

    override suspend fun refresh(): AppResult<Unit> = withContext(work) { inner.refresh() }
}

/** A paged list's refreshes, one at a time through [flight], so the newest page count is what is stored last. */
class OneAtATime<D>(private val inner: Resource<D>, private val flight: SingleFlight<AppResult<Unit>>) : Resource<D> {
    override fun observe(): Flow<Cached<D>?> = inner.observe()

    override suspend fun refresh(): AppResult<Unit> = flight.run { inner.refresh() }
}

/** One read-only endpoint whose answer is saved so the screen can be drawn offline. */
interface Resource<D> {
    /** The saved answer, or null before the first successful refresh. */
    fun observe(): Flow<Cached<D>?>

    suspend fun refresh(): AppResult<Unit>
}

/**
 * Fetches [R] from the server, saves its JSON under [cacheKey] and exposes it as the domain type [D].
 * A failed refresh leaves the saved answer untouched, except that a [forgetWhenGone] answer (one thing, such
 * as an item) is dropped when the server says that thing no longer exists. A saved answer that no longer
 * parses is treated as empty so the next refresh replaces it.
 */
class CachedResource<R, D>(
    private val cacheKey: String,
    private val serializer: KSerializer<R>,
    private val snapshots: SnapshotDao,
    private val json: Json,
    private val clock: AppClock,
    private val fetch: suspend () -> AppResult<R>,
    private val toDomain: (R) -> D,
    private val forgetWhenGone: Boolean = false
) : Resource<D> {
    // Room re-emits on any save to the table; only a changed row is decoded again.
    override fun observe(): Flow<Cached<D>?> = snapshots.observe(cacheKey).distinctUntilChanged().map { row ->
        row?.let { decode(it) }
    }

    override suspend fun refresh(): AppResult<Unit> = when (val result = fetch()) {
        is AppResult.Failure -> result.also {
            if (forgetWhenGone &&
                it.error == AppError.NotFound
            ) {
                snapshots.delete(cacheKey)
            }
        }
        is AppResult.Success -> save(result.value)
    }

    /** The answer is mapped before it is saved, so one that cannot be read never replaces a good saved one. */
    private suspend fun save(value: R): AppResult<Unit> = try {
        toDomain(value)
        snapshots.save(SnapshotEntity(cacheKey, json.encodeToString(serializer, value), clock.now().toEpochMilli()))
        if (cacheKey.startsWith(ITEM_PREFIX)) snapshots.trimItemSnapshots()
        AppResult.Success(Unit)
    } catch (e: SerializationException) {
        AppResult.Failure(AppError.BadResponse(e.message.orEmpty()))
    }

    private fun decode(row: SnapshotEntity): Cached<D>? = try {
        Cached(toDomain(json.decodeFromString(serializer, row.json)), Instant.ofEpochMilli(row.fetchedAt))
    } catch (e: SerializationException) {
        AppLog.warn("saved answer for ${row.cacheKey} no longer parses: ${e.message}")
        null
    }

    private companion object {
        const val ITEM_PREFIX = "item:"
    }
}
