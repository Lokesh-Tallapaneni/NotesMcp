package app.notesmcp.android.ui.feature.tasks

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.result.errorOrNull
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.repository.TaskRepository
import app.notesmcp.android.data.sync.RefreshTarget
import app.notesmcp.android.data.sync.SyncScheduler
import app.notesmcp.android.domain.freshness.Freshness
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.task.TaskFilters
import app.notesmcp.android.domain.task.TaskListLimits
import app.notesmcp.android.domain.task.TaskQuery
import app.notesmcp.android.domain.task.TaskSections
import app.notesmcp.android.domain.time.ServerDay
import app.notesmcp.android.ui.common.RefreshState
import app.notesmcp.android.ui.common.inlineNoticeOrNull
import app.notesmcp.android.ui.common.minuteTicker
import java.time.Instant
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

private const val STOP_TIMEOUT_MS = 5_000L

class TasksViewModel(
    repository: TaskRepository,
    private val scheduler: SyncScheduler,
    private val clock: AppClock,
    private val serverTimezone: () -> String?
) : ViewModel() {
    private val refresh = MutableStateFlow(RefreshState())
    private val query = MutableStateFlow(TaskQuery())

    val state: StateFlow<TasksUiState> = combine(
        combine(repository.observe(), repository.observeLimits(), ::TaskList),
        repository.lastUpdated(),
        refresh,
        query,
        minuteTicker()
    ) { tasks, lastUpdated, refreshState, currentQuery, _ ->
        toUiState(tasks, lastUpdated, refreshState, currentQuery)
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(STOP_TIMEOUT_MS), TasksUiState.Loading)

    fun onEvent(event: TasksUiEvent) {
        when (event) {
            TasksUiEvent.Refresh -> viewModelScope.launch {
                refresh.update { it.copy(refreshing = true) }
                val result = scheduler.refreshNow(RefreshTarget.TASKS)
                refresh.value = RefreshState(refreshing = false, error = result.errorOrNull())
            }
            is TasksUiEvent.SelectTab -> query.update { it.copy(tab = event.tab) }
            is TasksUiEvent.FilterChanged -> query.update { it.copy(text = event.text) }
            is TasksUiEvent.ShowDoneChanged -> query.update { it.copy(showDone = event.show) }
            is TasksUiEvent.MineChanged -> query.update { it.copy(mine = event.mine) }
            is TasksUiEvent.GroupChanged -> query.update { it.copy(group = event.group) }
            is TasksUiEvent.OrderChanged -> query.update { it.copy(order = event.order) }
            is TasksUiEvent.ViewApplied -> query.value = event.query
        }
    }

    suspend fun keepFresh() {
        scheduler.keepFresh(RefreshTarget.TASKS) { result ->
            refresh.value = RefreshState(refreshing = false, error = result.errorOrNull())
        }
    }

    private fun toUiState(
        list: TaskList,
        lastUpdated: Instant?,
        refreshState: RefreshState,
        currentQuery: TaskQuery
    ): TasksUiState {
        val now = clock.now()
        if (lastUpdated == null) {
            return refreshState.error?.let { TasksUiState.Error(it) } ?: TasksUiState.Loading
        }
        val tasks = list.tasks
        val timezone = serverTimezone()
        val today = ServerDay.today(now, timezone)
        val zone = ServerDay.zoneOf(timezone)
        val rows = TaskFilters.apply(tasks, currentQuery, today, zone)
        return TasksUiState.Content(
            totals = TaskFilters.totals(tasks, list.limits),
            tabs = TaskFilters.tabCounts(tasks, today, zone).map { (tab, count) -> TabCount(tab, count) },
            query = currentQuery,
            rows = rows,
            sections = TaskSections.of(rows, currentQuery.group, today, zone),
            hasAnyTasks = tasks.isNotEmpty(),
            freshness = Freshness.of(lastUpdated, now),
            refreshing = refreshState.refreshing,
            refreshError = refreshState.error?.inlineNoticeOrNull(),
            truncated = list.limits?.truncated == true
        )
    }
}

private data class TaskList(val tasks: List<TaskSummary>, val limits: TaskListLimits?)
