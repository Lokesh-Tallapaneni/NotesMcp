package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.local.SnapshotDao
import app.notesmcp.android.data.mapper.toDefinition
import app.notesmcp.android.data.mapper.toDetail
import app.notesmcp.android.data.mapper.toHits
import app.notesmcp.android.data.mapper.toOverview
import app.notesmcp.android.data.mapper.toRecordViews
import app.notesmcp.android.data.mapper.toRows
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.RecordsApi
import app.notesmcp.android.data.remote.dto.RecordPageDto
import app.notesmcp.android.data.remote.dto.RecordRowsDto
import app.notesmcp.android.data.remote.dto.RecordTypeDefinitionDto
import app.notesmcp.android.data.remote.dto.RecordsOverviewDto
import app.notesmcp.android.data.remote.dto.SavedViewsDto
import app.notesmcp.android.domain.model.RecordDetail
import app.notesmcp.android.domain.model.RecordMatches
import app.notesmcp.android.domain.model.RecordRows
import app.notesmcp.android.domain.model.RecordTypeDefinition
import app.notesmcp.android.domain.model.RecordsOverview
import app.notesmcp.android.domain.record.RecordFilterValue
import app.notesmcp.android.domain.record.RecordTableQuery
import app.notesmcp.android.domain.record.RecordView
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

    /** Pages read per list this session ("Load more" adds one); a list starts with one page. */
    private val pages = mutableMapOf<String, Int>()

    /** The list each type was last shown with, so a write refreshes what is on screen. */
    private val shown = mutableMapOf<String, RecordTableQuery>()

    private fun rowsKey(projectId: String, typeName: String, query: RecordTableQuery) =
        "records:$projectId:$typeName" + if (query.isDefault) "" else ":" + query.encode()

    /** A type's records in [query]'s order and filters, as many pages as this session has asked for. */
    fun rows(projectId: String, typeName: String, query: RecordTableQuery = RecordTableQuery()): Resource<RecordRows> {
        val key = rowsKey(projectId, typeName, query)
        shown["$projectId:$typeName"] = query
        return saved(
            key,
            RecordRowsDto.serializer(),
            { readRows(projectId, typeName, query, pages[key] ?: 1) },
            { it.toRows(zone()) }
        )
    }

    /** Reads one more page of the list and keeps it on later refreshes this session. */
    suspend fun loadMoreRows(projectId: String, typeName: String, query: RecordTableQuery): AppResult<Unit> {
        val key = rowsKey(projectId, typeName, query)
        pages[key] = (pages[key] ?: 1) + 1
        return rows(projectId, typeName, query).refresh()
    }

    fun definition(projectId: String, typeName: String): Resource<RecordTypeDefinition> = saved(
        "record-type:$projectId:$typeName",
        RecordTypeDefinitionDto.serializer(),
        { api.definition(projectId, typeName) },
        RecordTypeDefinitionDto::toDefinition
    )

    /** The views saved on the web for this type, read-only on the phone. */
    fun views(projectId: String, typeName: String): Resource<List<RecordView>> = saved(
        "record-views:$projectId:$typeName",
        SavedViewsDto.serializer(),
        {
            when (val definition = api.definition(projectId, typeName)) {
                is AppResult.Failure -> definition
                is AppResult.Success -> api.views(definition.value.id)
            }
        },
        SavedViewsDto::toRecordViews
    )

    private suspend fun readRows(
        projectId: String,
        typeName: String,
        query: RecordTableQuery,
        pageCount: Int
    ): AppResult<RecordRowsDto> {
        val filters = when (val sent = sentFilters(projectId, typeName, query)) {
            is AppResult.Failure -> return sent
            is AppResult.Success -> sent.value
        }
        var merged: RecordRowsDto? = null
        repeat(pageCount) {
            val cursor = merged?.let { it.nextCursor ?: return AppResult.Success(it) }
            val sort = query.sort
            val page = api.rows(
                projectId,
                typeName,
                sort?.field,
                sort?.descending == true,
                filters,
                cursor,
                query.text,
                withViolations = true
            )
            when (page) {
                is AppResult.Failure -> return page
                is AppResult.Success -> merged = merged?.plus(page.value) ?: page.value
            }
        }
        return AppResult.Success(checkNotNull(merged))
    }

    private fun RecordRowsDto.plus(next: RecordRowsDto) =
        copy(nextCursor = next.nextCursor, rows = rows + next.rows, violations = violations + next.violations)

    /** Each filter's value as its field's kind compares it, so the type's fields are read first. */
    private suspend fun sentFilters(
        projectId: String,
        typeName: String,
        query: RecordTableQuery
    ): AppResult<List<Triple<String, String, Any>>> {
        if (query.filters.isEmpty()) return AppResult.Success(emptyList())
        return api.definition(projectId, typeName).map { dto ->
            val definition = dto.toDefinition()
            query.filters.mapNotNull { filter ->
                val field = definition.field(filter.field) ?: return@mapNotNull null
                RecordFilterValue.of(field, filter.value, zone())?.let { Triple(filter.field, filter.op, it) }
            }
        }
    }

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
        shown["$projectId:$typeName"]?.takeIf { !it.isDefault }?.let { rows(projectId, typeName, it).refresh() }
        overview().refresh()
    }

    /** After a batch: the type's list (as shown and unfiltered) and the overview counts are read again. */
    suspend fun refreshType(projectId: String, typeName: String) {
        rows(projectId, typeName).refresh()
        shown["$projectId:$typeName"]?.takeIf { !it.isDefault }?.let { rows(projectId, typeName, it).refresh() }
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
