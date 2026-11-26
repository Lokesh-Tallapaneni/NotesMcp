package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.local.ItemDao
import app.notesmcp.android.data.local.ScopedItem
import app.notesmcp.android.data.local.SnapshotDao
import app.notesmcp.android.data.local.SyncStateDao
import app.notesmcp.android.data.mapper.toExtras
import app.notesmcp.android.data.mapper.toTaskSummary
import app.notesmcp.android.data.sync.SyncEngine
import app.notesmcp.android.data.sync.SyncScope
import app.notesmcp.android.data.sync.decodeTodayView
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.model.TodayContent
import app.notesmcp.android.domain.time.ServerDay
import java.time.Instant
import java.time.LocalDate
import java.time.format.DateTimeParseException
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.combine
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
    private val snapshots: SnapshotDao,
    private val sync: SyncEngine,
    private val clock: AppClock,
    private val serverTimezone: () -> String?
) : TodayRepository {
    /** The header shows the day the lists were made for, so yesterday's lists are never shown under today's date. */
    override fun observe(): Flow<TodayContent> = combine(
        items.observeScopes(TODAY_SCOPES),
        snapshots.observe(SyncScope.TODAY_VIEW)
    ) { rows, view ->
        val byScope = rows.groupBy(ScopedItem::scope)

        fun group(scope: String): List<TaskSummary> = byScope[scope].orEmpty().map(ScopedItem::toTaskSummary)
        val stored = decodeTodayView(view?.json)
        val day = listsDay(stored?.date, ServerDay.today(clock.now(), serverTimezone()))
        TodayContent(
            date = day.date,
            actNow = group(SyncScope.TODAY_ACT_NOW),
            holdingUp = group(SyncScope.TODAY_HOLDING_UP),
            restOfWeek = group(SyncScope.TODAY_REST_OF_WEEK),
            backFromSnooze = group(SyncScope.TODAY_BACK_FROM_SNOOZE),
            extras = stored?.extras?.toExtras(),
            fromEarlierDay = day.earlier,
            actNowHidden = stored?.overdueHidden ?: 0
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

/** The day Today's lists are for, and whether that is before the server's [today]. */
internal data class ListsDay(val date: LocalDate, val earlier: Boolean)

/** [stored] is the server's date for the saved lists (ISO); unknown or unreadable means the lists count as today's. */
internal fun listsDay(stored: String?, today: LocalDate): ListsDay {
    val day = stored?.let {
        try {
            LocalDate.parse(it)
        } catch (_: DateTimeParseException) {
            null
        }
    } ?: return ListsDay(today, earlier = false)
    return ListsDay(day, earlier = day.isBefore(today))
}
