package app.notesmcp.android.ui.feature.review

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.repository.ChangeReviewer
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

private const val STOP_TIMEOUT_MS = 5_000L

sealed interface ReviewNotice {
    val id: Long

    /** [title] names the item in the toast: "Kept: Pay rent". [changeIds] are what its Undo puts back to wait. */
    data class Accepted(override val id: Long, val title: String = "", val changeIds: List<Long> = emptyList()) :
        ReviewNotice

    /** [changeIds] are what the toast's Undo puts back. */
    data class Reverted(override val id: Long, val title: String = "", val changeIds: List<Long> = emptyList()) :
        ReviewNotice

    data class AllAccepted(override val id: Long) : ReviewNotice

    data class Failed(override val id: Long, val error: AppError) : ReviewNotice

    data class Unavailable(override val id: Long, val offline: Boolean) : ReviewNotice

    /** A choice was made while an earlier one is still being sent. */
    data class Busy(override val id: Long) : ReviewNotice
}

data class ReviewActionsUiState(
    val canWrite: Boolean = false,
    val online: Boolean = true,
    /** The label of this phone's own key; changes it made are not offered for review (spec 8.1). */
    val ownLabel: String? = null,
    val busy: Boolean = false,
    val notice: ReviewNotice? = null
)

sealed interface ReviewActionsEvent {
    data class Accept(val changeId: Long, val title: String = "") : ReviewActionsEvent

    data class Revert(val changeId: Long, val title: String = "") : ReviewActionsEvent

    /** Keep all, up to [upToId]: the newest change the list showed, so one that arrives later is not kept unseen. */
    data class AcceptAll(val upToId: Long) : ReviewActionsEvent

    /** The Undo in a "Kept" ([kept]) or "Reverted" toast: the changes wait in Review again. */
    data class Restore(val changeIds: List<Long>, val kept: Boolean) : ReviewActionsEvent

    data object TappedUnavailable : ReviewActionsEvent

    data class DismissNotice(val id: Long) : ReviewActionsEvent
}

/** Accept, revert and accept-all for the Inbox's agent changes. */
class ReviewActionsViewModel(
    private val reviewer: ChangeReviewer,
    canWrite: Flow<Boolean>,
    online: Flow<Boolean>,
    ownLabel: Flow<String?>
) : ViewModel() {
    private val local = MutableStateFlow(ReviewActionsUiState())
    private var nextNoticeId = 0L

    val state: StateFlow<ReviewActionsUiState> = combine(local, canWrite, online, ownLabel) {
            current,
            write,
            up,
            label
        ->
        current.copy(canWrite = write, online = up, ownLabel = label)
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(STOP_TIMEOUT_MS), ReviewActionsUiState())

    fun onEvent(event: ReviewActionsEvent) {
        when (event) {
            is ReviewActionsEvent.Accept -> run({ id, done ->
                ReviewNotice.Accepted(id, event.title, undoable(event.changeId, done))
            }) { reviewer.accept(event.changeId) }
            is ReviewActionsEvent.Revert -> run({ id, done ->
                ReviewNotice.Reverted(id, event.title, undoable(event.changeId, done))
            }) { reviewer.revert(event.changeId) }
            is ReviewActionsEvent.Restore -> restore(event.changeIds, event.kept)
            is ReviewActionsEvent.AcceptAll -> run({ id, _ -> ReviewNotice.AllAccepted(id) }) {
                reviewer.acceptAll(event.upToId)
            }
            ReviewActionsEvent.TappedUnavailable -> local.update { it.copy(notice = unavailable()) }
            is ReviewActionsEvent.DismissNotice ->
                local.update { if (it.notice?.id == event.id) it.copy(notice = null) else it }
        }
    }

    /** What an Undo may take back: nothing when somebody else reviewed the change first. */
    private fun undoable(changeId: Long, done: Boolean) = if (done) listOf(changeId) else emptyList()

    /** Why a dimmed choice cannot be made: one is still being sent, offline, or a key that can only view. */
    private fun unavailable(): ReviewNotice {
        val current = state.value
        return if (current.canWrite && current.online && current.busy) {
            ReviewNotice.Busy(nextNoticeId++)
        } else {
            ReviewNotice.Unavailable(nextNoticeId++, offline = current.canWrite && !current.online)
        }
    }

    /** [notice] gets the toast's id and whether this review is the one that counted. */
    private fun run(notice: (Long, Boolean) -> ReviewNotice, call: suspend () -> AppResult<Unit>) {
        val current = state.value
        if (!current.canWrite || !current.online || current.busy) {
            local.update { it.copy(notice = unavailable()) }
            return
        }
        local.update { it.copy(busy = true) }
        viewModelScope.launch {
            val result = call()
            local.update { it.copy(busy = false, notice = noticeFor(result, notice)) }
        }
    }

    /**
     * Puts undone changes back, oldest first, so stacked changes to one item are reapplied in order. Success
     * needs no toast (the rows come back); a refusal, such as an item edited since, is shown.
     */
    private fun restore(ids: List<Long>, kept: Boolean) {
        val current = state.value
        if (!current.canWrite || !current.online) {
            local.update { it.copy(notice = unavailable()) }
            return
        }
        viewModelScope.launch {
            val error = ids.reversed().mapNotNull { id ->
                (reviewer.restore(id, kept) as? AppResult.Failure)?.error?.takeIf { it != AppError.AlreadyReviewed }
            }.firstOrNull()
            local.update { it.copy(notice = error?.let { e -> ReviewNotice.Failed(nextNoticeId++, e) }) }
        }
    }

    private fun noticeFor(
        result: AppResult<Unit>,
        notice: (Long, Boolean) -> ReviewNotice
    ): ReviewNotice = when (result) {
        is AppResult.Success -> notice(nextNoticeId++, true)
        is AppResult.Failure -> when (result.error) {
            AppError.Offline -> ReviewNotice.Unavailable(nextNoticeId++, offline = true)
            // Reviewed from somewhere else in the meantime: the list refreshes and nothing is wrong.
            AppError.AlreadyReviewed -> notice(nextNoticeId++, false)
            else -> ReviewNotice.Failed(nextNoticeId++, result.error)
        }
    }
}
