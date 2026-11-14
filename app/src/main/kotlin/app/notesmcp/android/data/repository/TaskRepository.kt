package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.local.ItemDao
import app.notesmcp.android.data.local.ItemWithDetails
import app.notesmcp.android.data.local.SyncStateDao
import app.notesmcp.android.data.mapper.toTaskSummary
import app.notesmcp.android.data.sync.SyncEngine
import app.notesmcp.android.data.sync.SyncScope
import app.notesmcp.android.domain.model.TaskSummary
import java.time.Instant
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.map

interface TaskRepository {
    /** Every task the server listed on the last refresh (open and done), in server order. */
    fun observe(): Flow<List<TaskSummary>>

    fun lastUpdated(): Flow<Instant?>

    suspend fun refresh(): AppResult<Unit>
}

class DefaultTaskRepository(private val items: ItemDao, private val state: SyncStateDao, private val sync: SyncEngine) :
    TaskRepository {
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

    override suspend fun refresh(): AppResult<Unit> = sync.refreshTasks()
}
