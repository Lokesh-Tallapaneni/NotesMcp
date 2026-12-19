package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.domain.outbox.withQueued
import java.time.Duration
import java.time.Instant
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map

/** The same saved answer shown differently, for example Upcoming built from the saved tasks. */
fun <A, B> Resource<A>.mapValue(transform: (A) -> B): Resource<B> = object : Resource<B> {
    override fun observe(): Flow<Cached<B>?> = this@mapValue.observe().map { cached ->
        cached?.let { Cached(transform(it.value), it.fetchedAt) }
    }

    override suspend fun refresh(): AppResult<Unit> = this@mapValue.refresh()
}

/**
 * Two or three resources shown as one. It has data only once every part has some; its age is that of the oldest
 * part; a refresh refreshes every part and reports the first failure.
 */
fun <A, B, C> combineResources(a: Resource<A>, b: Resource<B>, join: (A, B) -> C): Resource<C> = object : Resource<C> {
    override fun observe(): Flow<Cached<C>?> = combine(a.observe(), b.observe()) { x, y ->
        if (x == null || y == null) null else Cached(join(x.value, y.value), oldest(x.fetchedAt, y.fetchedAt))
    }

    override suspend fun refresh(): AppResult<Unit> = firstFailure(a.refresh(), b.refresh())
}

fun <A, B, C, D> combineResources(
    a: Resource<A>,
    b: Resource<B>,
    c: Resource<C>,
    join: (A, B, C) -> D
): Resource<D> = object : Resource<D> {
    override fun observe(): Flow<Cached<D>?> = combine(a.observe(), b.observe(), c.observe()) { x, y, z ->
        if (x == null || y == null || z == null) {
            null
        } else {
            Cached(join(x.value, y.value, z.value), oldest(x.fetchedAt, y.fetchedAt, z.fetchedAt))
        }
    }

    override suspend fun refresh(): AppResult<Unit> = firstFailure(a.refresh(), b.refresh(), c.refresh())
}

/** [this] joined with a flow that has no age of its own, such as the server's day, redrawn when either changes. */
fun <A, B, C> Resource<A>.combineWith(other: Flow<B>, join: (A, B) -> C): Resource<C> = object : Resource<C> {
    override fun observe(): Flow<Cached<C>?> = combine(this@combineWith.observe(), other) { cached, value ->
        cached?.let { Cached(join(it.value, value), it.fetchedAt) }
    }

    override suspend fun refresh(): AppResult<Unit> = this@combineWith.refresh()
}

/**
 * Refreshes only when the saved answer is missing or older than [maxAge], for a list many screens read (projects)
 * that would otherwise be fetched again on every screen that opens.
 */
suspend fun <D> Resource<D>.refreshIfOlderThan(maxAge: Duration, clock: AppClock): AppResult<Unit> {
    val saved = observe().first()
    val fresh = saved != null && Duration.between(saved.fetchedAt, clock.now()) < maxAge
    return if (fresh) AppResult.Success(Unit) else refresh()
}

private fun oldest(vararg times: Instant): Instant = times.min()

private fun firstFailure(vararg results: AppResult<Unit>): AppResult<Unit> =
    results.firstOrNull { it is AppResult.Failure } ?: AppResult.Success(Unit)

/** Today as a [Resource]: it has data once it has been refreshed from the server at least once. */
fun TodayRepository.asResource(): Resource<app.notesmcp.android.domain.model.TodayContent> =
    object : Resource<app.notesmcp.android.domain.model.TodayContent> {
        override fun observe(): Flow<Cached<app.notesmcp.android.domain.model.TodayContent>?> =
            combine(this@asResource.observe(), lastUpdated()) { content, updated ->
                updated?.let { Cached(content, it) }
            }

        override suspend fun refresh(): AppResult<Unit> = this@asResource.refresh()
    }

/** The saved tasks as a [Resource]. */
fun TaskRepository.asResource(): Resource<List<app.notesmcp.android.domain.model.TaskSummary>> =
    object : Resource<List<app.notesmcp.android.domain.model.TaskSummary>> {
        override fun observe(): Flow<Cached<List<app.notesmcp.android.domain.model.TaskSummary>>?> =
            combine(this@asResource.observe(), lastUpdated()) { tasks, updated -> updated?.let { Cached(tasks, it) } }

        override suspend fun refresh(): AppResult<Unit> = this@asResource.refresh()
    }

/** [this] with the queued changes of the person laid over it (see [withQueued]); refresh still reads the server. */
fun Resource<app.notesmcp.android.domain.model.ItemDetail>.withQueuedChanges(
    queued: Flow<List<app.notesmcp.android.domain.outbox.QueuedChange>>
): Resource<app.notesmcp.android.domain.model.ItemDetail> {
    val inner = this
    return object : Resource<app.notesmcp.android.domain.model.ItemDetail> {
        override fun observe(): Flow<Cached<app.notesmcp.android.domain.model.ItemDetail>?> =
            combine(inner.observe(), queued) { saved, changes ->
                saved?.let { Cached(it.value.withQueued(changes), it.fetchedAt) }
            }

        override suspend fun refresh(): AppResult<Unit> = inner.refresh()
    }
}
