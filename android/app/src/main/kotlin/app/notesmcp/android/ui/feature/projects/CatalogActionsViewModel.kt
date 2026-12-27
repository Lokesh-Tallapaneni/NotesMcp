package app.notesmcp.android.ui.feature.projects

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.repository.CatalogEditor
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.edit.CatalogDone
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

private const val STOP_TIMEOUT_MS = 5_000L

sealed interface CatalogNotice {
    val id: Long

    /** [stillRunning]: a source sync the server is still doing in the background. */
    data class Done(
        override val id: Long,
        val action: CatalogAction,
        val stillRunning: Boolean = false,
        /** A restored project went to the top level because its parent is archived. */
        val movedToRoot: Boolean = false,
        /** A disconnected source stays connected because its sign-in is set in the server's environment. */
        val stillConnected: Boolean = false,
        /** An allowed run that starts when its automation's limits let it. */
        val queued: Boolean = false
    ) : CatalogNotice

    data class Failed(override val id: Long, val error: AppError) : CatalogNotice

    data class Unavailable(override val id: Long, val offline: Boolean) : CatalogNotice

    /** The key can write but not administer. */
    data class NeedsAdmin(override val id: Long) : CatalogNotice

    /** A control was tapped while an earlier action of this screen is still running. */
    data class Busy(override val id: Long) : CatalogNotice

    /** Something done on another screen's dialog, already in words ("Created: Planner"). */
    data class Said(override val id: Long, val text: String) : CatalogNotice
}

data class CatalogUiState(
    val canWrite: Boolean = false,
    val canAdmin: Boolean = false,
    val online: Boolean = true,
    val busy: Boolean = false,
    val notice: CatalogNotice? = null
) {
    val available: Boolean get() = canWrite && online && !busy

    /** Rules and sync: an admin key on top of the usual. */
    val adminAvailable: Boolean get() = available && canAdmin
}

sealed interface CatalogEvent {
    data class Run(val action: CatalogAction) : CatalogEvent

    data object TappedUnavailable : CatalogEvent

    /** An admin-only control was tapped: say why when the key cannot administer. */
    data object TappedAdminOnly : CatalogEvent

    data class DismissNotice(val id: Long) : CatalogEvent

    /** Shows [text] as the toast: an agent created or a conversation started in a dialog. */
    data class Say(val text: String) : CatalogEvent
}

/** Rename, archive and merge on projects and tags. */
class CatalogActionsViewModel(
    private val editor: CatalogEditor,
    canWrite: Flow<Boolean>,
    online: Flow<Boolean>,
    canAdmin: Flow<Boolean> = flowOf(false)
) : ViewModel() {
    private val local = MutableStateFlow(CatalogUiState())
    private var nextNoticeId = 0L

    val state: StateFlow<CatalogUiState> = combine(local, canWrite, online, canAdmin) { current, write, up, admin ->
        current.copy(canWrite = write, online = up, canAdmin = admin)
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(STOP_TIMEOUT_MS), CatalogUiState())

    fun onEvent(event: CatalogEvent) {
        when (event) {
            is CatalogEvent.Run -> run(event.action)
            CatalogEvent.TappedUnavailable -> local.update { it.copy(notice = unavailable()) }
            CatalogEvent.TappedAdminOnly -> local.update { it.copy(notice = adminOrUnavailable(state.value)) }
            is CatalogEvent.Say -> local.update { it.copy(notice = CatalogNotice.Said(nextNoticeId++, event.text)) }
            is CatalogEvent.DismissNotice ->
                local.update { if (it.notice?.id == event.id) it.copy(notice = null) else it }
        }
    }

    /** Why a dimmed control cannot be used: still busy, offline, or a key that can only view. */
    private fun unavailable(): CatalogNotice {
        val current = state.value
        return if (current.canWrite && current.online && current.busy) {
            CatalogNotice.Busy(nextNoticeId++)
        } else {
            CatalogNotice.Unavailable(nextNoticeId++, offline = current.canWrite && !current.online)
        }
    }

    private fun adminOrUnavailable(current: CatalogUiState): CatalogNotice =
        if (current.canWrite && !current.canAdmin) CatalogNotice.NeedsAdmin(nextNoticeId++) else unavailable()

    private fun run(action: CatalogAction) {
        val current = state.value
        if (!current.canWrite || !current.online) {
            local.update { it.copy(notice = unavailable()) }
            return
        }
        if (current.busy) {
            local.update { it.copy(notice = CatalogNotice.Busy(nextNoticeId++)) }
            return
        }
        local.update { it.copy(busy = true) }
        viewModelScope.launch {
            val result = editor.perform(action)
            local.update { it.copy(busy = false, notice = noticeFor(result, action)) }
        }
    }

    private fun noticeFor(result: AppResult<CatalogDone>, action: CatalogAction): CatalogNotice = when (result) {
        is AppResult.Success ->
            CatalogNotice.Done(
                nextNoticeId++,
                action,
                stillRunning = result.value == CatalogDone.STILL_RUNNING,
                movedToRoot = result.value == CatalogDone.MOVED_TO_ROOT,
                stillConnected = result.value == CatalogDone.STILL_CONNECTED,
                queued = result.value == CatalogDone.QUEUED
            )
        is AppResult.Failure ->
            if (result.error == AppError.Offline) {
                CatalogNotice.Unavailable(nextNoticeId++, offline = true)
            } else {
                CatalogNotice.Failed(nextNoticeId++, result.error)
            }
    }
}
