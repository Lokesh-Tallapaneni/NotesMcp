package app.notesmcp.android.ui.feature.tasks

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.data.repository.BatchEditor
import app.notesmcp.android.data.repository.BatchResult
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.edit.inverse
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

sealed interface BatchNotice {
    val id: Long

    /** Every item changed. */
    data class Done(
        override val id: Long,
        val count: Int,
        val action: ItemAction,
        val queued: Boolean = false,
        /** The items that changed, so Undo reverses exactly those. */
        val changed: List<String> = emptyList(),
        /** The item's title when one named item changed, so the toast can say which. */
        val title: String? = null,
        /** Where the items went, named for people ("Data / API"), when the change has a destination. */
        val target: String? = null
    ) : BatchNotice

    /** Some changed and some did not; [firstError] explains the first that did not. */
    data class Partial(override val id: Long, val done: Int, val failed: Int, val firstError: AppError) : BatchNotice

    data class Failed(override val id: Long, val error: AppError) : BatchNotice

    data class Unavailable(override val id: Long, val offline: Boolean) : BatchNotice
}

data class BatchUiState(
    val canWrite: Boolean = false,
    val online: Boolean = true,
    val busy: Boolean = false,
    val selected: Set<String> = emptySet(),
    val notice: BatchNotice? = null
) {
    val selecting: Boolean get() = selected.isNotEmpty()
}

sealed interface BatchEvent {
    data class Toggle(val id: String) : BatchEvent

    data object ClearSelection : BatchEvent

    /** Runs [action] on the selection; [target] names its destination in the toast (a project's path). */
    data class RunOnSelection(val action: ItemAction, val target: String? = null) : BatchEvent

    /** Selects every row in [ids], the tasks the screen shows. */
    data class SelectAll(val ids: List<String>) : BatchEvent

    /** Runs [action] on one item that is not part of a selection (a swipe); [title] names it in the toast. */
    data class RunOn(val id: String, val action: ItemAction, val title: String? = null) : BatchEvent

    /** Reverses the change that notice [noticeId] reported. */
    data class Undo(val noticeId: Long) : BatchEvent

    data object TappedUnavailable : BatchEvent

    data class DismissNotice(val id: Long) : BatchEvent
}

/** Selecting rows and acting on them one request per item, with per-item results (spec 8.2). */
class BatchActionsViewModel(private val batch: BatchEditor, canWrite: Flow<Boolean>, online: Flow<Boolean>) :
    ViewModel() {
    private val local = MutableStateFlow(BatchUiState())
    private var nextNoticeId = 0L

    val state: StateFlow<BatchUiState> = combine(local, canWrite, online) { current, write, up ->
        current.copy(canWrite = write, online = up)
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(STOP_TIMEOUT_MS), BatchUiState())

    fun onEvent(event: BatchEvent) {
        when (event) {
            is BatchEvent.Toggle -> local.update { it.copy(selected = it.selected.toggled(event.id)) }
            BatchEvent.ClearSelection -> local.update { it.copy(selected = emptySet()) }
            is BatchEvent.SelectAll -> local.update { it.copy(selected = event.ids.toSet()) }
            is BatchEvent.RunOnSelection ->
                run(Run(state.value.selected.toList(), event.action, clear = true, target = event.target))
            is BatchEvent.RunOn -> run(Run(listOf(event.id), event.action, clear = false, title = event.title))
            is BatchEvent.Undo -> undo(event.noticeId)
            BatchEvent.TappedUnavailable -> local.update { it.copy(notice = unavailable()) }
            is BatchEvent.DismissNotice -> local.update {
                if (it.notice?.id ==
                    event.id
                ) {
                    it.copy(notice = null)
                } else {
                    it
                }
            }
        }
    }

    private fun undo(noticeId: Long) {
        val done = state.value.notice as? BatchNotice.Done ?: return
        val back = done.action.inverse()
        if (done.id != noticeId || back == null || done.changed.isEmpty()) return
        local.update { it.copy(notice = null) }
        viewModelScope.launch {
            val result = batch.perform(done.changed, back)
            // The undo names the same item ("Reopened: Call Sam"), with no Undo of an Undo.
            val notice = noticeFor(result, back, queued = !state.value.online, undoable = false)
            val named = (notice as? BatchNotice.Done)?.copy(title = done.title) ?: notice
            local.update { it.copy(notice = named) }
        }
    }

    private fun Set<String>.toggled(id: String): Set<String> = if (id in this) this - id else this + id

    private fun unavailable(): BatchNotice {
        val current = state.value
        return BatchNotice.Unavailable(nextNoticeId++, offline = current.canWrite && !current.online)
    }

    private fun run(asked: Run) {
        val current = state.value
        if (asked.ids.isEmpty() || current.busy) return
        if (!current.canWrite || (!current.online && !asked.action.queueable())) {
            local.update { it.copy(notice = unavailable()) }
            return
        }
        local.update { it.copy(busy = true) }
        val run = asked.copy(queued = !current.online)
        viewModelScope.launch {
            val result = batch.perform(run.ids, run.action)
            local.update { after(it, result, run) }
        }
    }

    /** What was asked: the items, the change, whether it clears the selection, and whether it was queued offline. */
    private data class Run(
        val ids: List<String>,
        val action: ItemAction,
        val clear: Boolean,
        val queued: Boolean = false,
        val title: String? = null,
        val target: String? = null
    )

    private fun after(state: BatchUiState, result: BatchResult, run: Run): BatchUiState {
        // Items that failed stay selected so the user can retry just those.
        val remaining = if (run.clear) state.selected.filter { it in result.failures }.toSet() else state.selected
        val notice = noticeFor(result, run.action, run.queued, ids = run.ids)
        val named = if (notice is BatchNotice.Done) {
            notice.copy(title = run.title.takeIf { run.ids.size == 1 }, target = run.target)
        } else {
            notice
        }
        return state.copy(busy = false, selected = remaining, notice = named)
    }

    private fun noticeFor(
        result: BatchResult,
        action: ItemAction,
        queued: Boolean,
        undoable: Boolean = true,
        ids: List<String> = emptyList()
    ): BatchNotice {
        val first = result.failures.values.firstOrNull()
        return when {
            first == null -> BatchNotice.Done(
                nextNoticeId++,
                result.succeeded,
                action,
                queued,
                changed = if (undoable) ids.filter { it !in result.failures } else emptyList()
            )
            first == AppError.Offline -> BatchNotice.Unavailable(nextNoticeId++, offline = true)
            result.succeeded == 0 -> BatchNotice.Failed(nextNoticeId++, first)
            else -> BatchNotice.Partial(nextNoticeId++, result.succeeded, result.failed, first)
        }
    }
}
