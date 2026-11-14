package app.notesmcp.android.ui.feature.tasks

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.domain.freshness.Freshness
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.task.TaskQuery
import app.notesmcp.android.domain.task.TaskTab
import app.notesmcp.android.domain.task.TaskTotals

/** A tab with the number of open tasks it holds. */
data class TabCount(val tab: TaskTab, val count: Int)

sealed interface TasksUiState {
    data object Loading : TasksUiState

    data class Error(val error: AppError) : TasksUiState

    /**
     * Synced. [rows] may be empty either because the server has no tasks ([hasAnyTasks] false) or because the
     * tab and filter match none of them.
     */
    data class Content(
        val totals: TaskTotals,
        val tabs: List<TabCount>,
        val query: TaskQuery,
        val rows: List<TaskSummary>,
        val hasAnyTasks: Boolean,
        val freshness: Freshness,
        val refreshing: Boolean,
        val refreshError: AppError?
    ) : TasksUiState
}

sealed interface TasksUiEvent {
    data object Refresh : TasksUiEvent

    data class SelectTab(val tab: TaskTab) : TasksUiEvent

    data class FilterChanged(val text: String) : TasksUiEvent

    data class ShowDoneChanged(val show: Boolean) : TasksUiEvent
}
