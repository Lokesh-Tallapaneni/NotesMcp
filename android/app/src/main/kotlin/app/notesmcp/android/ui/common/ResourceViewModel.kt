package app.notesmcp.android.ui.common

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.errorOrNull
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.repository.Resource
import app.notesmcp.android.data.sync.SyncScheduler
import app.notesmcp.android.domain.freshness.Freshness
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

private const val STOP_TIMEOUT_MS = 5_000L
private const val DEFAULT_INTERVAL_MS = 300_000L

/** Every state a read-only screen can be in. */
sealed interface ResourceState<out D> {
    data object Loading : ResourceState<Nothing>

    data class Error(val error: AppError) : ResourceState<Nothing>

    data class Content<D>(
        val value: D,
        val freshness: Freshness,
        val refreshing: Boolean,
        /** A refresh failed while saved data is on screen; offline and key problems have the top banner. */
        val refreshError: AppError?
    ) : ResourceState<D>
}

/** View model for any screen that shows one [Resource]: saved data first, refreshed while visible. */
class ResourceViewModel<D>(
    private val resource: Resource<D>,
    private val scheduler: SyncScheduler,
    private val clock: AppClock,
    private val intervalMs: Long = DEFAULT_INTERVAL_MS,
    /** False for data an item write cannot change (saved views): read on its timer only. */
    private val followsItems: Boolean = true
) : ViewModel() {
    private val refresh = MutableStateFlow(RefreshState())

    val state: StateFlow<ResourceState<D>> = combine(resource.observe(), refresh, minuteTicker()) {
            cached,
            refreshState,
            _
        ->
        when {
            cached == null && refreshState.error != null -> ResourceState.Error(refreshState.error)
            cached == null -> ResourceState.Loading
            else -> ResourceState.Content(
                value = cached.value,
                freshness = Freshness.of(cached.fetchedAt, clock.now()),
                refreshing = refreshState.refreshing,
                refreshError = refreshState.error?.inlineNoticeOrNull()
            )
        }
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(STOP_TIMEOUT_MS), ResourceState.Loading)

    fun refreshNow() {
        viewModelScope.launch {
            refresh.update { it.copy(refreshing = true) }
            val result = scheduler.refreshNow(resource::refresh)
            refresh.value = RefreshState(refreshing = false, error = result.errorOrNull())
        }
    }

    /** Runs while the screen is visible; the screen cancels it when it is not. */
    /** How old the saved answer is, or null when nothing is saved. */
    private suspend fun savedAgeMs(): Long? =
        resource.observe().first()?.let { clock.now().toEpochMilli() - it.fetchedAt.toEpochMilli() }

    suspend fun keepFresh() {
        scheduler.keepFresh(intervalMs, resource::refresh, ::savedAgeMs, followsItems) { result ->
            refresh.value = RefreshState(refreshing = false, error = result.errorOrNull())
        }
    }
}
