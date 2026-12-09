package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.flatMap
import app.notesmcp.android.data.local.ItemDao
import app.notesmcp.android.data.local.ItemWithDetails
import app.notesmcp.android.data.local.SnapshotDao
import app.notesmcp.android.data.local.SyncStateDao
import app.notesmcp.android.data.mapper.toSyncedItem
import app.notesmcp.android.data.mapper.toTaskSummary
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.data.remote.dto.TaskListDto
import app.notesmcp.android.data.sync.SyncEngine
import app.notesmcp.android.data.sync.SyncScope
import app.notesmcp.android.data.sync.decodeLimits
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.task.TaskListLimits
import app.notesmcp.android.domain.task.TaskSearchPage
import app.notesmcp.android.domain.task.TaskServerQuery
import app.notesmcp.android.domain.task.TaskTab
import java.time.Instant
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.map

interface TaskRepository {
    /** Every task the server listed on the last refresh (open and done), in server order. */
    fun observe(): Flow<List<TaskSummary>>

    fun lastUpdated(): Flow<Instant?>

    /** What the server said about the whole list on the last refresh; null before the first one. */
    fun observeLimits(): Flow<TaskListLimits?>

    suspend fun refresh(): AppResult<Unit>

    /** Reads the next page of open tasks (a server that pages); kept on later refreshes this session. */
    suspend fun loadMore(): AppResult<Unit>

    /**
     * The server's answer to [asked] (`tasks/view?q=&tab=&assignee=`), the page after [previous] with its rows kept in
     * front. Not saved: it is read again when it is asked again.
     */
    suspend fun search(
        asked: TaskServerQuery,
        includeDone: Boolean,
        previous: TaskSearchPage? = null
    ): AppResult<TaskSearchPage>
}

class DefaultTaskRepository(
    private val items: ItemDao,
    private val state: SyncStateDao,
    private val snapshots: SnapshotDao,
    private val sync: SyncEngine,
    private val api: NotesApi
) : TaskRepository {
    /** Tasks created on this phone and not sent yet come first, marked pending. */
    override fun observe(): Flow<List<TaskSummary>> = combine(
        items.observePending(),
        items.observeScope(SyncScope.TASKS_ALL)
    ) { pending, synced ->
        pending.filter { it.item.isTask }.map(ItemWithDetails::toTaskSummary) +
            synced.map(ItemWithDetails::toTaskSummary)
    }

    override fun lastUpdated(): Flow<Instant?> =
        state.observe(SyncScope.TASKS).map { row -> row?.lastSuccessAt?.let(Instant::ofEpochMilli) }

    override fun observeLimits(): Flow<TaskListLimits?> =
        snapshots.observe(SyncScope.TASKS_LIMITS).map { decodeLimits(it?.json) }

    override suspend fun refresh(): AppResult<Unit> = sync.refreshTasks()

    override suspend fun loadMore(): AppResult<Unit> = sync.loadMoreTasks()

    override suspend fun search(
        asked: TaskServerQuery,
        includeDone: Boolean,
        previous: TaskSearchPage?
    ): AppResult<TaskSearchPage> = api.tasks(
        includeDone = includeDone,
        cursor = previous?.nextCursor,
        limit = SEARCH_PAGE,
        q = asked.text.ifBlank { null },
        tab = asked.tab.takeIf { it != TaskTab.ALL_OPEN }?.wire,
        assignee = if (asked.mine) "me" else null
    ).flatMap { page -> searchPage(asked, page, previous) }

    private fun searchPage(
        asked: TaskServerQuery,
        page: TaskListDto,
        previous: TaskSearchPage?
    ): AppResult<TaskSearchPage> {
        val rows = page.tasks.map { it.toSyncedItem(0L) }
        rows.firstNotNullOfOrNull { it as? AppResult.Failure }?.let { return it }
        val summaries = rows.map { (it as AppResult.Success).value.toTaskSummary() }
        val tabs = page.tabCounts.orEmpty().mapNotNull { (wire, n) ->
            TaskTab.entries.firstOrNull { it.wire == wire }?.let { it to n }
        }.toMap()
        val all = (previous?.rows.orEmpty() + summaries).distinctBy { it.id }
        return AppResult.Success(
            TaskSearchPage(asked.text, all, page.total ?: all.size, tabs, page.nextCursor, asked.tab, asked.mine)
        )
    }

    private companion object {
        /** Matches read per page: one screenful many times over, small enough to arrive quickly. */
        const val SEARCH_PAGE = 500
    }
}
