package app.notesmcp.android.ui.feature.tasks

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.domain.freshness.Freshness
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.task.TaskGroup
import app.notesmcp.android.domain.task.TaskOrder
import app.notesmcp.android.domain.task.TaskQuery
import app.notesmcp.android.domain.task.TaskSection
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
        val sections: List<TaskSection>,
        val hasAnyTasks: Boolean,
        val freshness: Freshness,
        val refreshing: Boolean,
        val refreshError: AppError?,
        /** The server left some tasks out of the list; the done total still counts them all. */
        val truncated: Boolean = false,
        /** Open tasks not listed yet that "Load more" can read (paging servers); 0 hides the row. */
        val moreLeft: Int = 0,
        /** "Assigned to me" can match something: a name is set in Settings, or a source marks tasks as mine. */
        val mineAvailable: Boolean = true
    ) : TasksUiState
}

sealed interface TasksUiEvent {
    data object Refresh : TasksUiEvent

    data object LoadMore : TasksUiEvent

    /** Tasks were changed from this list (completed, snoozed, archived): the server's matches are read again. */
    data object TasksChanged : TasksUiEvent

    data class SelectTab(val tab: TaskTab) : TasksUiEvent

    data class FilterChanged(val text: String) : TasksUiEvent

    data class ShowDoneChanged(val show: Boolean) : TasksUiEvent

    data class MineChanged(val mine: Boolean) : TasksUiEvent

    data class GroupChanged(val group: TaskGroup) : TasksUiEvent

    data class OrderChanged(val order: TaskOrder) : TasksUiEvent

    data class BoardChanged(val board: Boolean) : TasksUiEvent

    /** Replaces every choice with those of a saved view. */
    data class ViewApplied(val query: TaskQuery) : TasksUiEvent
}
