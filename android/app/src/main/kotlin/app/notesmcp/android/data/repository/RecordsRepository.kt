package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.local.SnapshotDao
import app.notesmcp.android.data.mapper.toDetail
import app.notesmcp.android.data.mapper.toHits
import app.notesmcp.android.data.mapper.toOverview
import app.notesmcp.android.data.mapper.toRows
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.RecordsApi
import app.notesmcp.android.data.remote.dto.RecordPageDto
import app.notesmcp.android.data.remote.dto.RecordRowsDto
import app.notesmcp.android.data.remote.dto.RecordsOverviewDto
import app.notesmcp.android.domain.model.RecordDetail
import app.notesmcp.android.domain.model.RecordMatches
import app.notesmcp.android.domain.model.RecordRows
import app.notesmcp.android.domain.model.RecordsOverview
import app.notesmcp.android.domain.time.ServerDay
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.serialization.json.Json

/** The record screens' saved answers (read-only), so they open offline like every other list. */
class RecordsRepository(
    private val api: RecordsApi,
    private val snapshots: SnapshotDao,
    private val clock: AppClock,
    private val work: CoroutineDispatcher,
    private val serverTimezone: () -> String? = { null },
    private val json: Json = ApiClient.defaultJson
) : RecordSearch {
    private fun zone() = ServerDay.zoneOf(serverTimezone())

    fun overview(): Resource<RecordsOverview> = saved(
        "records-overview",
        RecordsOverviewDto.serializer(),
        { api.overview() },
        RecordsOverviewDto::toOverview
    )

    fun rows(projectId: String, typeName: String): Resource<RecordRows> = saved(
        "records:$projectId:$typeName",
        RecordRowsDto.serializer(),
        { api.rows(projectId, typeName) },
        { it.toRows(zone()) }
    )

    fun record(id: String): Resource<RecordDetail> = saved(
        "record:$id",
        RecordPageDto.serializer(),
        { api.page(id) },
        { it.toDetail(zone()) },
        forgetWhenGone = true
    )

    /** The record as it is on the server now, for the edit form (never the saved copy). */
    suspend fun detail(id: String): AppResult<RecordDetail> = api.page(id).map { it.toDetail(zone()) }

    /** After a write: the record, its type's list and the overview counts are read again. */
    suspend fun refreshAfterWrite(projectId: String, typeName: String, id: String) {
        record(id).refresh()
        rows(projectId, typeName).refresh()
        overview().refresh()
    }

    /** Matches are not saved: a search is asked fresh each time. */
    override suspend fun find(text: String, cursor: String?): AppResult<RecordMatches> =
        when (val result = api.search(text, cursor)) {
            is AppResult.Success -> AppResult.Success(
                RecordMatches(result.value.toHits(), result.value.total, result.value.nextCursor)
            )
            is AppResult.Failure -> result
        }

    private fun <R, D> saved(
        key: String,
        serializer: kotlinx.serialization.KSerializer<R>,
        fetch: suspend () -> AppResult<R>,
        toDomain: (R) -> D,
        forgetWhenGone: Boolean = false
    ): Resource<D> = DispatchedResource(
        CachedResource(key, serializer, snapshots, json, clock, fetch, toDomain, forgetWhenGone),
        work
    )
}
