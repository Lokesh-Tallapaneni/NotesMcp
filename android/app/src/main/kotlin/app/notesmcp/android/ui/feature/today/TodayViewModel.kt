package app.notesmcp.android.ui.feature.today

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.result.errorOrNull
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.repository.TodayRepository
import app.notesmcp.android.data.sync.RefreshTarget
import app.notesmcp.android.data.sync.SyncScheduler
import app.notesmcp.android.domain.freshness.Freshness
import app.notesmcp.android.domain.model.TodayContent
import app.notesmcp.android.ui.common.RefreshState
import app.notesmcp.android.ui.common.inlineNoticeOrNull
import app.notesmcp.android.ui.common.minuteTicker
import java.time.Instant
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

private const val STOP_TIMEOUT_MS = 5_000L

class TodayViewModel(
    private val repository: TodayRepository,
    private val scheduler: SyncScheduler,
    private val clock: AppClock
) : ViewModel() {
    private val refresh = MutableStateFlow(RefreshState())

    val state: StateFlow<TodayUiState> = combine(
        repository.observe(),
        repository.lastUpdated(),
        refresh,
        minuteTicker()
    ) { content, lastUpdated, refreshState, _ -> toUiState(content, lastUpdated, refreshState) }
        .stateIn(viewModelScope, SharingStarted.WhileSubscribed(STOP_TIMEOUT_MS), TodayUiState.Loading)

    fun onEvent(event: TodayUiEvent) {
        when (event) {
            TodayUiEvent.Refresh -> viewModelScope.launch {
                refresh.update { it.copy(refreshing = true) }
                val result = scheduler.refreshNow(RefreshTarget.TODAY)
                refresh.value = RefreshState(refreshing = false, error = result.errorOrNull())
            }
        }
    }

    private suspend fun savedAgeMs(): Long? =
        repository.lastUpdated().first()?.let { clock.now().toEpochMilli() - it.toEpochMilli() }

    /** Runs while the screen is visible; the screen cancels it when it is not. */
    suspend fun keepFresh() {
        scheduler.keepFresh(RefreshTarget.TODAY, ::savedAgeMs) { result ->
            refresh.value = RefreshState(refreshing = false, error = result.errorOrNull())
        }
    }

    private fun toUiState(content: TodayContent, lastUpdated: Instant?, refreshState: RefreshState): TodayUiState {
        val freshness = Freshness.of(lastUpdated, clock.now())
        return when {
            lastUpdated == null && refreshState.error != null -> TodayUiState.Error(refreshState.error)
            lastUpdated == null -> TodayUiState.Loading
            content.isEmpty ->
                TodayUiState.Empty(content.date, freshness, refreshState.refreshing, content.fromEarlierDay)
            else -> TodayUiState.Content(
                date = content.date,
                actNow = content.actNow,
                holdingUp = content.holdingUp,
                backFromSnooze = content.backFromSnooze,
                freshness = freshness,
                refreshing = refreshState.refreshing,
                refreshError = refreshState.error?.inlineNoticeOrNull(),
                fromEarlierDay = content.fromEarlierDay,
                extras = content.extras,
                actNowHidden = content.actNowHidden,
                upcomingCount = content.restOfWeek.size
            )
        }
    }
}
