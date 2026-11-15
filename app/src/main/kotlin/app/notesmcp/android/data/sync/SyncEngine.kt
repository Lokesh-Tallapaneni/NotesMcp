package app.notesmcp.android.data.sync

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.local.ItemDao
import app.notesmcp.android.data.local.NavCountsDao
import app.notesmcp.android.data.local.SyncStateDao
import app.notesmcp.android.data.local.SyncStateEntity
import app.notesmcp.android.data.local.SyncedItem
import app.notesmcp.android.data.mapper.toEntity
import app.notesmcp.android.data.mapper.toSyncedItem
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.data.remote.dto.TaskRowDto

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
                val today = result.value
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
                    AppResult.Success(Unit)
                }
            }
        }
    }

    suspend fun refreshTasks(): AppResult<Unit> = recorded(SyncScope.TASKS) {
        when (val result = api.tasks(includeDone = true)) {
            is AppResult.Failure -> result
            is AppResult.Success -> when (val mapped = rows(result.value.tasks, clock.now().toEpochMilli())) {
                is AppResult.Failure -> mapped
                is AppResult.Success -> {
                    items.replaceScopes(mapOf(SyncScope.TASKS_ALL to mapped.value))
                    AppResult.Success(Unit)
                }
            }
        }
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
