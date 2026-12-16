package app.notesmcp.android.ui.feature.today

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.domain.freshness.Freshness
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.model.TodayExtras
import java.time.LocalDate

/** Everything the Today screen can be showing. */
sealed interface TodayUiState {
    /** Nothing saved yet and the first refresh is still running. */
    data object Loading : TodayUiState

    /** Nothing saved and the first refresh failed. */
    data class Error(val error: AppError) : TodayUiState

    /** Synced, and no group has anything in it. */
    data class Empty(
        val date: LocalDate,
        val freshness: Freshness,
        val refreshing: Boolean,
        val fromEarlierDay: Boolean = false
    ) : TodayUiState

    data class Content(
        val date: LocalDate,
        val actNow: List<TaskSummary>,
        val holdingUp: List<TaskSummary>,
        val backFromSnooze: List<TaskSummary>,
        val freshness: Freshness,
        val refreshing: Boolean,
        /** A refresh failed while saved data is on screen; the banner above covers plain offline. */
        val refreshError: AppError?,
        /** The lists are an earlier day's (no refresh since midnight); the screen says so. */
        val fromEarlierDay: Boolean = false,
        val extras: TodayExtras? = null,
        /** Overdue tasks the server left out of [actNow]; a row leads to them on Tasks. */
        val actNowHidden: Int = 0,
        /** Open tasks due in the next seven days after today; See upcoming shows only when there are some. */
        val upcomingCount: Int = 0
    ) : TodayUiState
}

sealed interface TodayUiEvent {
    data object Refresh : TodayUiEvent
}
