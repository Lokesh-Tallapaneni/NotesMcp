package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.local.ItemDao
import app.notesmcp.android.data.local.ScopedItem
import app.notesmcp.android.data.local.SyncStateDao
import app.notesmcp.android.data.mapper.toTaskSummary
import app.notesmcp.android.data.sync.SyncEngine
import app.notesmcp.android.data.sync.SyncScope
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.model.TodayContent
import app.notesmcp.android.domain.time.ServerDay
import java.time.Instant
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map

interface TodayRepository {
    fun observe(): Flow<TodayContent>

    /** When Today last came from the server, or null if it never has. */
    fun lastUpdated(): Flow<Instant?>

    suspend fun refresh(): AppResult<Unit>
}

class DefaultTodayRepository(
    private val items: ItemDao,
    private val state: SyncStateDao,
    private val sync: SyncEngine,
    private val clock: AppClock,
    private val serverTimezone: () -> String?
) : TodayRepository {
    override fun observe(): Flow<TodayContent> = items.observeScopes(TODAY_SCOPES).map { rows ->
        val byScope = rows.groupBy(ScopedItem::scope)

        fun group(scope: String): List<TaskSummary> = byScope[scope].orEmpty().map(ScopedItem::toTaskSummary)
        TodayContent(
            date = ServerDay.today(clock.now(), serverTimezone()),
            actNow = group(SyncScope.TODAY_ACT_NOW),
            holdingUp = group(SyncScope.TODAY_HOLDING_UP),
            restOfWeek = group(SyncScope.TODAY_REST_OF_WEEK),
            backFromSnooze = group(SyncScope.TODAY_BACK_FROM_SNOOZE)
        )
    }

    override fun lastUpdated(): Flow<Instant?> =
        state.observe(SyncScope.TODAY).map { row -> row?.lastSuccessAt?.let(Instant::ofEpochMilli) }

    override suspend fun refresh(): AppResult<Unit> = sync.refreshToday()

    private companion object {
        val TODAY_SCOPES = listOf(
            SyncScope.TODAY_ACT_NOW,
            SyncScope.TODAY_HOLDING_UP,
            SyncScope.TODAY_REST_OF_WEEK,
            SyncScope.TODAY_BACK_FROM_SNOOZE
        )
    }
}
