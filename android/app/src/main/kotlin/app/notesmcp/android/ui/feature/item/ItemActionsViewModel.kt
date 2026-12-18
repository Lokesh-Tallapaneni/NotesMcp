package app.notesmcp.android.ui.feature.item

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.repository.ItemEditor
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.edit.LOCAL_SOURCE
import app.notesmcp.android.domain.edit.needsLocalItem
import app.notesmcp.android.domain.edit.queueable
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

private const val STOP_TIMEOUT_MS = 5_000L

/** What the one-line message at the bottom of the item page says. [id] makes a repeated message show again. */
sealed interface ActionNotice {
    val id: Long

    data class Done(override val id: Long, val action: ItemAction) : ActionNotice

    data class Failed(override val id: Long, val error: AppError) : ActionNotice

    data class Unavailable(override val id: Long, val offline: Boolean) : ActionNotice

    /** The phone is offline: the change is kept and sent when the connection is back. */
    data class Queued(override val id: Long, val action: ItemAction) : ActionNotice

    data class Message(override val id: Long, val messageRes: Int) : ActionNotice

    /** The item comes from [source], which does not let this be changed from here. */
    data class ReadOnly(override val id: Long, val source: String) : ActionNotice
}

data class ItemActionsUiState(
    val canWrite: Boolean = false,
    val online: Boolean = true,
    val busy: Boolean = false,
    val pinned: Boolean = false,
    val notice: ActionNotice? = null,
    /** The server refused a completion because the item waits on others; the user may force it. */
    val forceCompleteOffered: Boolean = false,
    /** Where the item comes from, once the page has it. */
    val source: String? = null
) {
    /** Complete, reopen, snooze and due date still work offline: they wait in the queue. */
    val canQueue: Boolean get() = canWrite && !busy

    /** A provider's item: archive, snooze, edit, move and tags are refused by the server, so they are not offered. */
    val providerItem: Boolean get() = source != null && source != LOCAL_SOURCE
}

sealed interface ItemActionsEvent {
    data class Run(val action: ItemAction) : ItemActionsEvent

    /** A control that is unavailable was tapped: say why instead of doing nothing. */
    data object TappedUnavailable : ItemActionsEvent

    /** A control the item's source does not allow was tapped. */
    data object TappedReadOnly : ItemActionsEvent

    /** Shows a plain message, for problems found before any request (a file that is too big). */
    data class ShowMessage(val messageRes: Int) : ItemActionsEvent

    data object ForceComplete : ItemActionsEvent

    data object DismissForce : ItemActionsEvent

    data class DismissNotice(val id: Long) : ItemActionsEvent
}

/** Runs the online-only actions on one item and tells the page how each one went. */
class ItemActionsViewModel(
    private val itemId: String,
    private val editor: ItemEditor,
    canWrite: Flow<Boolean>,
    online: Flow<Boolean>,
    pinned: Flow<Boolean>,
    source: Flow<String?>
) : ViewModel() {
    private val local = MutableStateFlow(ItemActionsUiState())
    private var nextNoticeId = 0L

    val state: StateFlow<ItemActionsUiState> =
        combine(local, canWrite, online, pinned, source) { current, write, up, pin, from ->
            current.copy(canWrite = write, online = up, pinned = pin, source = from)
        }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(STOP_TIMEOUT_MS), ItemActionsUiState())

    fun onEvent(event: ItemActionsEvent) {
        when (event) {
            is ItemActionsEvent.Run -> run(event.action)
            ItemActionsEvent.TappedUnavailable -> local.update { it.copy(notice = unavailableNotice()) }
            ItemActionsEvent.TappedReadOnly -> local.update { it.copy(notice = readOnlyNotice()) }
            is ItemActionsEvent.ShowMessage ->
                local.update { it.copy(notice = ActionNotice.Message(nextNoticeId++, event.messageRes)) }
            ItemActionsEvent.ForceComplete -> {
                local.update { it.copy(forceCompleteOffered = false) }
                run(ItemAction.Complete(force = true))
            }
            ItemActionsEvent.DismissForce -> local.update { it.copy(forceCompleteOffered = false) }
            is ItemActionsEvent.DismissNotice ->
                local.update { if (it.notice?.id == event.id) it.copy(notice = null) else it }
        }
    }

    private fun unavailableNotice(): ActionNotice {
        val current = state.value
        return ActionNotice.Unavailable(nextNoticeId++, offline = current.canWrite && !current.online)
    }

    private fun readOnlyNotice(): ActionNotice = ActionNotice.ReadOnly(nextNoticeId++, state.value.source.orEmpty())

    private fun run(action: ItemAction) {
        val current = state.value
        if (!current.canWrite || (!current.online && !action.queueable())) {
            local.update { it.copy(notice = unavailableNotice()) }
            return
        }
        if (current.providerItem && action.needsLocalItem()) {
            local.update { it.copy(notice = readOnlyNotice()) }
            return
        }
        if (current.busy) return
        local.update { it.copy(busy = true) }
        viewModelScope.launch {
            val result = editor.perform(itemId, action)
            local.update { finished(it, action, result, queued = !current.online) }
        }
    }

    /** A request that could not reach the server reads as "needs a connection", like a control that was dimmed. */
    private fun failureNotice(error: AppError, action: ItemAction): ActionNotice = when {
        error == AppError.Offline -> ActionNotice.Unavailable(nextNoticeId++, offline = true)
        error == AppError.ReadOnlyItem && state.value.source != null -> readOnlyNotice()
        error is AppError.Conflict && action is ItemAction.TickBodyTask ->
            ActionNotice.Message(nextNoticeId++, R.string.notice_stale_tick)
        else -> ActionNotice.Failed(nextNoticeId++, error)
    }

    private fun finished(
        state: ItemActionsUiState,
        action: ItemAction,
        result: AppResult<Unit>,
        queued: Boolean
    ): ItemActionsUiState =
        when (result) {
            is AppResult.Success -> state.copy(
                busy = false,
                notice = if (queued) {
                    ActionNotice.Queued(nextNoticeId++, action)
                } else {
                    ActionNotice.Done(nextNoticeId++, action)
                }
            )
            is AppResult.Failure -> state.copy(
                busy = false,
                forceCompleteOffered = result.error is AppError.Blocked && action is ItemAction.Complete,
                notice = failureNotice(result.error, action)
            )
        }
}
