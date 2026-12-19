package app.notesmcp.android.data.sync

import app.notesmcp.android.core.dispatchers.SingleFlight
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.local.ItemDao
import app.notesmcp.android.data.local.NavCountsDao
import app.notesmcp.android.data.local.SnapshotDao
import app.notesmcp.android.data.local.SnapshotEntity
import app.notesmcp.android.data.local.SyncStateDao
import app.notesmcp.android.data.local.SyncStateEntity
import app.notesmcp.android.data.local.SyncedItem
import app.notesmcp.android.data.mapper.toEntity
import app.notesmcp.android.data.mapper.toSyncedItem
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.data.remote.dto.TaskListDto
import app.notesmcp.android.data.remote.dto.TaskRowDto
import app.notesmcp.android.data.remote.dto.TodayExtrasDto
import app.notesmcp.android.domain.task.TaskListLimits
import app.notesmcp.android.domain.task.TaskTab
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

/** The named sets of data a refresh replaces. */
object SyncScope {
    const val COUNTS = "counts"
    const val TODAY = "today"
    const val TASKS = "tasks"

    const val TODAY_ACT_NOW = "today.act_now"
    const val TODAY_HOLDING_UP = "today.holding_up"
    const val TODAY_REST_OF_WEEK = "today.rest_of_week"
    const val TODAY_BACK_FROM_SNOOZE = "today.back_from_snooze"
    const val TASKS_ALL = "tasks.all"

    /** Snapshot key of the day Today's lists are for and the extras from the same answer. */
    const val TODAY_VIEW = "today.view"

    /** Snapshot key of the Tasks list's [TaskListLimits]. */
    const val TASKS_LIMITS = "tasks.limits"
}

/**
 * Fetch, map, reconcile, record (spec 9.3). A failure leaves the previous data untouched and is recorded in
 * sync_state; nothing here knows about screens or Android.
 */
class SyncEngine(
    private val api: NotesApi,
    private val items: ItemDao,
    private val counts: NavCountsDao,
    private val state: SyncStateDao,
    private val snapshots: SnapshotDao,
    private val clock: AppClock,
    private val onUnauthorized: () -> Unit = {}
) {
    suspend fun refreshCounts(): AppResult<Unit> = recorded(SyncScope.COUNTS) {
        when (val result = api.navCounts()) {
            is AppResult.Failure -> result
            is AppResult.Success -> {
                counts.save(result.value.toEntity())
                AppResult.Success(Unit)
            }
        }
    }

    suspend fun refreshToday(): AppResult<Unit> = recorded(SyncScope.TODAY) {
        when (val result = api.today()) {
            is AppResult.Failure -> result
            is AppResult.Success -> {
                val now = clock.now().toEpochMilli()
                val today = result.value.lists
                val woken = today.backFromSnooze.map { it.toSyncedItem(now) }
                val groups = mapOf(
                    SyncScope.TODAY_ACT_NOW to rows(today.actNow, now),
                    SyncScope.TODAY_REST_OF_WEEK to rows(today.restOfWeek, now),
                    SyncScope.TODAY_BACK_FROM_SNOOZE to AppResult.Success(woken)
                )
                val failed = groups.values.firstNotNullOfOrNull { it as? AppResult.Failure }
                if (failed != null) {
                    failed
                } else {
                    val resolved = groups.mapValues { (_, rows) -> (rows as AppResult.Success).value }
                    items.replaceScopes(
                        resolved + (SyncScope.TODAY_HOLDING_UP to today.holdingUp.map { it.toSyncedItem(now) })
                    )
                    val view = encodeTodayView(StoredToday(today.date, result.value.extras, today.overdueHidden))
                    snapshots.save(SnapshotEntity(SyncScope.TODAY_VIEW, view, now))
                    AppResult.Success(Unit)
                }
            }
        }
    }

    /** Every refresh and "Load more" of the task list runs under this, so their answers are stored in order. */
    private val tasksFlight = SingleFlight<AppResult<Unit>>()

    /** Pages of open tasks a refresh reads: the first, plus one per "Load more" this session. */
    private var openPages = 1

    /** The last answers stored, so "Load more" reads only the next page instead of every page again. */
    private var lastOpen: TaskListDto? = null
    private var lastWithDone: TaskListDto? = null

    /** Reads one more page of open tasks and keeps it on later refreshes (until the app restarts). */
    suspend fun loadMoreTasks(): AppResult<Unit> = tasksFlight.exclusive {
        val open = lastOpen
        val cursor = open?.nextCursor
        if (cursor == null) {
            openPages++
            null
        } else {
            nextOpenPage(open, cursor)
        }
    } ?: refreshTasks()

    private suspend fun nextOpenPage(open: TaskListDto, cursor: String): AppResult<Unit> =
        recorded(SyncScope.TASKS) {
            when (val result = api.tasks(includeDone = false, cursor = cursor, limit = MORE_TASKS)) {
                is AppResult.Failure -> result
                is AppResult.Success -> {
                    val page = result.value
                    val more = open.copy(
                        tasks = (open.tasks + page.tasks).distinctBy { it.id },
                        nextCursor = page.nextCursor.takeIf { page.tasks.isNotEmpty() }
                    )
                    // Counted only once shown, so a page that failed is not read by the next refresh.
                    storeTasks(more, lastWithDone).also { if (it is AppResult.Success) openPages++ }
                }
            }
        }

    /** Open tasks are asked for on their own, so done rows can never push an open task past the server's row cap. */
    suspend fun refreshTasks(): AppResult<Unit> = tasksFlight.run { readTasks() }

    private suspend fun readTasks(): AppResult<Unit> = recorded(SyncScope.TASKS) {
        val open = when (val result = openPages()) {
            is AppResult.Failure -> return@recorded result
            is AppResult.Success -> result.value
        }
        val withDone = if (open.doneTotal > 0) {
            when (val result = api.tasks(includeDone = true)) {
                is AppResult.Failure -> return@recorded result
                is AppResult.Success -> result.value
            }
        } else {
            null
        }
        storeTasks(open, withDone)
    }

    private suspend fun storeTasks(open: TaskListDto, withDone: TaskListDto?): AppResult<Unit> {
        val merged = mergeTaskLists(open, withDone)
        val now = clock.now().toEpochMilli()
        return when (val mapped = rows(merged.rows, now)) {
            is AppResult.Failure -> mapped
            is AppResult.Success -> {
                items.replaceScopes(mapOf(SyncScope.TASKS_ALL to mapped.value))
                snapshots.save(SnapshotEntity(SyncScope.TASKS_LIMITS, encodeLimits(merged.limits), now))
                lastOpen = open
                lastWithDone = withDone
                AppResult.Success(Unit)
            }
        }
    }

    /** The first page, then further pages while the budget allows; one answer carrying the last page's paging. */
    private suspend fun openPages(): AppResult<TaskListDto> {
        val first = when (val result = api.tasks(includeDone = false)) {
            is AppResult.Failure -> return result
            is AppResult.Success -> result.value
        }
        val rows = first.tasks.toMutableList()
        var next = first.nextCursor
        var read = 1
        // Pages, not rows: a server that clips the page size must not make a refresh read everything.
        while (next != null && read < openPages) {
            read++
            val page = when (val result = api.tasks(includeDone = false, cursor = next, limit = MORE_TASKS)) {
                is AppResult.Failure -> return result
                is AppResult.Success -> result.value
            }
            rows += page.tasks
            next = page.nextCursor.takeIf { page.tasks.isNotEmpty() }
        }
        return AppResult.Success(first.copy(tasks = rows.distinctBy { it.id }, nextCursor = next))
    }

    private fun rows(dtos: List<TaskRowDto>, now: Long): AppResult<List<SyncedItem>> {
        val mapped = dtos.map { it.toSyncedItem(now) }
        val failure = mapped.firstNotNullOfOrNull { it as? AppResult.Failure }
        return failure ?: AppResult.Success(mapped.map { (it as AppResult.Success).value })
    }

    private suspend fun recorded(scope: String, block: suspend () -> AppResult<Unit>): AppResult<Unit> {
        val attempt = clock.now().toEpochMilli()
        val previous = state.get(scope)
        val result = block()
        val error = (result as? AppResult.Failure)?.error
        if (error == AppError.Unauthorized) onUnauthorized()
        state.save(
            SyncStateEntity(
                scope = scope,
                lastSuccessAt = if (error == null) attempt else previous?.lastSuccessAt,
                lastAttemptAt = attempt,
                lastError = error?.let(::describe)
            )
        )
        return result
    }

    private fun describe(error: AppError): String = error::class.simpleName.orEmpty()
}

/** Open tasks read by each "Load more": half a server page, so one tap stays quick. */
private const val MORE_TASKS = 1000

/** The rows of the Tasks list and what the server said about the whole of it. */
internal data class TaskListParts(val rows: List<TaskRowDto>, val limits: TaskListLimits)

/**
 * Every open task from [open], then the done tasks from [withDone] (null when the server has none). The list is cut
 * only when open tasks are missing: the server caps the done rows it sends, and their total is counted anyway.
 */
internal fun mergeTaskLists(open: TaskListDto, withDone: TaskListDto?): TaskListParts {
    val openRows = open.tasks.filter { !it.done }
    val openIds = openRows.mapTo(mutableSetOf()) { it.id }
    val doneRows = withDone?.tasks.orEmpty().filter { it.done && it.id !in openIds }.distinctBy { it.id }
    val truncated = open.nextCursor != null
    val tabCounts = open.tabCounts.orEmpty().mapNotNull { (wire, count) ->
        TaskTab.entries.firstOrNull { it.wire == wire }?.let { it to count }
    }.toMap()
    val limits = TaskListLimits(open.doneTotal, truncated, tabCounts, open.total, moreOpen = open.nextCursor != null)
    return TaskListParts(openRows + doneRows, limits)
}

@Serializable
private data class StoredLimits(
    val doneTotal: Int,
    val truncated: Boolean,
    val tabCounts: Map<String, Int> = emptyMap(),
    val openTotal: Int? = null,
    val moreOpen: Boolean = false
)

private val storedJson = Json { ignoreUnknownKeys = true }

internal fun encodeLimits(limits: TaskListLimits): String =
    storedJson.encodeToString(
        StoredLimits.serializer(),
        StoredLimits(
            limits.doneTotal,
            limits.truncated,
            limits.tabCounts.mapKeys { it.key.wire },
            limits.openTotal,
            limits.moreOpen
        )
    )

/** Null for nothing stored; a row that does not parse is a bug in this file, so it is not hidden. */
fun decodeLimits(json: String?): TaskListLimits? {
    val stored = json?.let { storedJson.decodeFromString(StoredLimits.serializer(), it) } ?: return null
    val tabCounts = stored.tabCounts.mapNotNull { (wire, count) ->
        TaskTab.entries.firstOrNull { it.wire == wire }?.let { it to count }
    }.toMap()
    return TaskListLimits(stored.doneTotal, stored.truncated, tabCounts, stored.openTotal, stored.moreOpen)
}

/** The day Today's lists were made for, as the server wrote it, and the extras from the same answer. */
@Serializable
data class StoredToday(val date: String, val extras: TodayExtrasDto, val overdueHidden: Int = 0)

internal fun encodeTodayView(view: StoredToday): String = storedJson.encodeToString(StoredToday.serializer(), view)

/** Null for nothing stored; a row that does not parse is a bug in this file, so it is not hidden. */
fun decodeTodayView(json: String?): StoredToday? =
    json?.let { storedJson.decodeFromString(StoredToday.serializer(), it) }
