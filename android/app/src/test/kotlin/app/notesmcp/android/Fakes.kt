package app.notesmcp.android

import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.core.connectivity.ConnectivityMonitor
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.repository.CountsRepository
import app.notesmcp.android.data.repository.TaskRepository
import app.notesmcp.android.data.repository.TodayRepository
import app.notesmcp.android.data.sync.SyncScheduler
import app.notesmcp.android.domain.model.NavCounts
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.model.TodayContent
import app.notesmcp.android.domain.task.TaskListLimits
import app.notesmcp.android.domain.task.TaskSearchPage
import app.notesmcp.android.domain.task.TaskServerQuery
import java.time.Instant
import java.time.LocalDate
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

val FIXED_NOW: Instant = Instant.parse("2026-11-13T12:00:00Z")
val FIXED_DAY: LocalDate = LocalDate.of(2026, 11, 13)

class FixedClock(var now: Instant = FIXED_NOW) : AppClock {
    override fun now(): Instant = now
}

fun task(
    id: String,
    title: String = id,
    status: TaskStatus = TaskStatus.OPEN,
    dueAt: String? = null,
    done: Boolean = false,
    project: String? = null,
    tags: List<String> = emptyList(),
    pending: Boolean = false
) = TaskSummary(
    id = id,
    title = title,
    status = status,
    daysOverdue = 0,
    dueAt = dueAt,
    done = done,
    projectName = project,
    source = "local",
    tags = tags,
    priority = null,
    waitingOn = 0,
    holdsUp = 0,
    pending = pending
)

class FakeTodayRepository : TodayRepository {
    val content = MutableStateFlow(TodayContent(FIXED_DAY, emptyList(), emptyList(), emptyList(), emptyList()))
    val updated = MutableStateFlow<Instant?>(null)
    var refreshResult: AppResult<Unit> = AppResult.Success(Unit)
    var refreshCount = 0

    override fun observe(): Flow<TodayContent> = content

    override fun lastUpdated(): Flow<Instant?> = updated

    override suspend fun refresh(): AppResult<Unit> {
        refreshCount++
        if (refreshResult is AppResult.Success) updated.value = FIXED_NOW
        return refreshResult
    }
}

class FakeTaskRepository : TaskRepository {
    val limits = MutableStateFlow<TaskListLimits?>(null)
    var loadMoreCount = 0
    var searchResult: AppResult<TaskSearchPage>? = null
    val searches = mutableListOf<String>()
    val asks = mutableListOf<TaskServerQuery>()

    override suspend fun search(
        asked: TaskServerQuery,
        includeDone: Boolean,
        previous: TaskSearchPage?
    ): AppResult<TaskSearchPage> {
        asks += asked
        if (asked.text.isNotEmpty()) searches += asked.text
        return searchResult ?: AppResult.Failure(AppError.Offline)
    }

    override suspend fun loadMore(): AppResult<Unit> {
        loadMoreCount++
        return AppResult.Success(Unit)
    }

    override fun observeLimits(): Flow<TaskListLimits?> = limits

    val tasks = MutableStateFlow<List<TaskSummary>>(emptyList())
    val updated = MutableStateFlow<Instant?>(null)
    var refreshResult: AppResult<Unit> = AppResult.Success(Unit)
    var refreshCount = 0

    override fun observe(): Flow<List<TaskSummary>> = tasks

    override fun lastUpdated(): Flow<Instant?> = updated

    override suspend fun refresh(): AppResult<Unit> {
        refreshCount++
        if (refreshResult is AppResult.Success) updated.value = FIXED_NOW
        return refreshResult
    }
}

class FakeCountsRepository : CountsRepository {
    val counts = MutableStateFlow<NavCounts?>(null)
    var refreshCount = 0

    override fun observe(): Flow<NavCounts?> = counts

    override suspend fun refresh(): AppResult<Unit> {
        refreshCount++
        return AppResult.Success(Unit)
    }
}

class FakeConnectivity(initial: ConnectionState = ConnectionState.ONLINE) : ConnectivityMonitor {
    override val state = MutableStateFlow(initial)
}

class Scenario {
    val today = FakeTodayRepository()
    val tasks = FakeTaskRepository()
    val counts = FakeCountsRepository()
    val connectivity = FakeConnectivity()
    val keyRejected = MutableStateFlow(false)
    val itemChanges = MutableSharedFlow<Unit>(extraBufferCapacity = 8)
    val liveConnected = MutableStateFlow(false)

    /** The scheduler's clock in ms; a test that needs time sets it to the test scheduler's. */
    var clock: () -> Long = { 0L }
    val scheduler =
        SyncScheduler(
            connectivity,
            today,
            tasks,
            counts,
            keyRejected as StateFlow<Boolean>,
            itemChanges,
            liveConnected,
            now = { clock() }
        )
}

val OFFLINE: AppResult<Unit> = AppResult.Failure(AppError.Offline)
