package app.notesmcp.android.ui.feature.inbox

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

    /** [title] names the item in the toast: "Kept: Pay rent". */
    data class Accepted(override val id: Long, val title: String = "") : ReviewNotice

    data class Reverted(override val id: Long, val title: String = "") : ReviewNotice

    data class AllAccepted(override val id: Long) : ReviewNotice

    /** One run kept or undone: how many went through, and the first refusal when some did not. */
    data class RunReviewed(
        override val id: Long,
        val kept: Boolean,
        val done: Int,
        val failed: Int,
        val firstError: AppError?
    ) : ReviewNotice

    data class Failed(override val id: Long, val error: AppError) : ReviewNotice

    data class Unavailable(override val id: Long, val offline: Boolean) : ReviewNotice
}

data class InboxActionsUiState(
    val canWrite: Boolean = false,
    val online: Boolean = true,
    /** The label of this phone's own key; changes it made are not offered for review (spec 8.1). */
    val ownLabel: String? = null,
    val busy: Boolean = false,
    val notice: ReviewNotice? = null
)

sealed interface InboxActionsEvent {
    data class Accept(val changeId: Long, val title: String = "") : InboxActionsEvent

    data class Revert(val changeId: Long, val title: String = "") : InboxActionsEvent

    data object AcceptAll : InboxActionsEvent

    /** Keep or Undo every change of one run (one actor, minutes apart), as the web's "Keep 6" and "Undo 6". */
    data class ReviewRun(val changeIds: List<Long>, val keep: Boolean) : InboxActionsEvent

    data object TappedUnavailable : InboxActionsEvent

    data class DismissNotice(val id: Long) : InboxActionsEvent
}

/** Accept, revert and accept-all for the Inbox's agent changes. */
class InboxActionsViewModel(
    private val reviewer: ChangeReviewer,
    canWrite: Flow<Boolean>,
    online: Flow<Boolean>,
    ownLabel: Flow<String?>
) : ViewModel() {
    private val local = MutableStateFlow(InboxActionsUiState())
    private var nextNoticeId = 0L

    val state: StateFlow<InboxActionsUiState> = combine(local, canWrite, online, ownLabel) {
            current,
            write,
            up,
            label
        ->
        current.copy(canWrite = write, online = up, ownLabel = label)
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(STOP_TIMEOUT_MS), InboxActionsUiState())

    fun onEvent(event: InboxActionsEvent) {
        when (event) {
            is InboxActionsEvent.Accept ->
                run({ ReviewNotice.Accepted(it, event.title) }) { reviewer.accept(event.changeId) }
            is InboxActionsEvent.Revert ->
                run({ ReviewNotice.Reverted(it, event.title) }) { reviewer.revert(event.changeId) }
            InboxActionsEvent.AcceptAll -> run(ReviewNotice::AllAccepted) { reviewer.acceptAll() }
            is InboxActionsEvent.ReviewRun -> reviewRun(event.changeIds, event.keep)
            InboxActionsEvent.TappedUnavailable -> local.update { it.copy(notice = unavailable()) }
            is InboxActionsEvent.DismissNotice ->
                local.update { if (it.notice?.id == event.id) it.copy(notice = null) else it }
        }
    }

    private fun unavailable(): ReviewNotice {
        val current = state.value
        return ReviewNotice.Unavailable(nextNoticeId++, offline = current.canWrite && !current.online)
    }

    private fun run(done: (Long) -> ReviewNotice, call: suspend () -> AppResult<Unit>) {
        val current = state.value
        if (!current.canWrite || !current.online) {
            local.update { it.copy(notice = unavailable()) }
            return
        }
        if (current.busy) return
        local.update { it.copy(busy = true) }
        viewModelScope.launch {
            val result = call()
            local.update { it.copy(busy = false, notice = noticeFor(result, done)) }
        }
    }

    private fun reviewRun(ids: List<Long>, keep: Boolean) {
        val current = state.value
        if (!current.canWrite || !current.online) {
            local.update { it.copy(notice = unavailable()) }
            return
        }
        if (current.busy) return
        local.update { it.copy(busy = true) }
        viewModelScope.launch {
            // One at a time, newest first, so undoing stacked changes to one item unwinds them in order.
            val errors = ids.mapNotNull { id ->
                val result = if (keep) reviewer.accept(id) else reviewer.revert(id)
                (result as? AppResult.Failure)?.error?.takeIf { it != AppError.AlreadyReviewed }
            }
            val notice = ReviewNotice.RunReviewed(
                id = nextNoticeId++,
                kept = keep,
                done = ids.size - errors.size,
                failed = errors.size,
                firstError = errors.firstOrNull()
            )
            local.update { it.copy(busy = false, notice = notice) }
        }
    }

    private fun noticeFor(result: AppResult<Unit>, done: (Long) -> ReviewNotice): ReviewNotice = when (result) {
        is AppResult.Success -> done(nextNoticeId++)
        is AppResult.Failure -> when (result.error) {
            AppError.Offline -> ReviewNotice.Unavailable(nextNoticeId++, offline = true)
            // Reviewed from somewhere else in the meantime: the list refreshes and nothing is wrong.
            AppError.AlreadyReviewed -> done(nextNoticeId++)
            else -> ReviewNotice.Failed(nextNoticeId++, result.error)
        }
    }
}
