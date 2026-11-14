package app.notesmcp.android.ui.feature.projects

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.repository.CatalogEditor
import app.notesmcp.android.domain.edit.CatalogAction
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

private const val STOP_TIMEOUT_MS = 5_000L

sealed interface CatalogNotice {
    val id: Long

    data class Done(override val id: Long, val action: CatalogAction) : CatalogNotice

    data class Failed(override val id: Long, val error: AppError) : CatalogNotice

    data class Unavailable(override val id: Long, val offline: Boolean) : CatalogNotice
}

data class CatalogUiState(
    val canWrite: Boolean = false,
    val online: Boolean = true,
    val busy: Boolean = false,
    val notice: CatalogNotice? = null
) {
    val available: Boolean get() = canWrite && online && !busy
}

sealed interface CatalogEvent {
    data class Run(val action: CatalogAction) : CatalogEvent

    data object TappedUnavailable : CatalogEvent

    data class DismissNotice(val id: Long) : CatalogEvent
}

/** Rename, archive and merge on projects and tags. */
class CatalogActionsViewModel(private val editor: CatalogEditor, canWrite: Flow<Boolean>, online: Flow<Boolean>) :
    ViewModel() {
    private val local = MutableStateFlow(CatalogUiState())
    private var nextNoticeId = 0L

    val state: StateFlow<CatalogUiState> = combine(local, canWrite, online) { current, write, up ->
        current.copy(canWrite = write, online = up)
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(STOP_TIMEOUT_MS), CatalogUiState())

    fun onEvent(event: CatalogEvent) {
        when (event) {
            is CatalogEvent.Run -> run(event.action)
            CatalogEvent.TappedUnavailable -> local.update { it.copy(notice = unavailable()) }
            is CatalogEvent.DismissNotice ->
                local.update { if (it.notice?.id == event.id) it.copy(notice = null) else it }
        }
    }

    private fun unavailable(): CatalogNotice {
        val current = state.value
        return CatalogNotice.Unavailable(nextNoticeId++, offline = current.canWrite && !current.online)
    }

    private fun run(action: CatalogAction) {
        val current = state.value
        if (!current.canWrite || !current.online) {
            local.update { it.copy(notice = unavailable()) }
            return
        }
        if (current.busy) return
        local.update { it.copy(busy = true) }
        viewModelScope.launch {
            val result = editor.perform(action)
            local.update { it.copy(busy = false, notice = noticeFor(result, action)) }
        }
    }

    private fun noticeFor(result: AppResult<Unit>, action: CatalogAction): CatalogNotice = when (result) {
        is AppResult.Success -> CatalogNotice.Done(nextNoticeId++, action)
        is AppResult.Failure ->
            if (result.error == AppError.Offline) {
                CatalogNotice.Unavailable(nextNoticeId++, offline = true)
            } else {
                CatalogNotice.Failed(nextNoticeId++, result.error)
            }
    }
}
