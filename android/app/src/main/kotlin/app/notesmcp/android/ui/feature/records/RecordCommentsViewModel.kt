package app.notesmcp.android.ui.feature.records

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.repository.RecordCommentChange
import app.notesmcp.android.data.repository.RecordComments
import app.notesmcp.android.domain.model.ItemComment
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

private const val STOP_TIMEOUT_MS = 5_000L

/** What a change to the thread said: [undo] is the change Undo makes, null when there is none. */
sealed interface RecordCommentNotice {
    val id: Long

    data class Done(override val id: Long, val change: RecordCommentChange, val undo: RecordCommentChange?) :
        RecordCommentNotice

    data class Failed(override val id: Long, val error: AppError) : RecordCommentNotice
}

data class RecordCommentsState(
    val comments: List<ItemComment> = emptyList(),
    /** Why the thread could not be read; the comments read before stay. */
    val error: AppError? = null,
    val busy: Boolean = false,
    /** Online with a write key: the thread's buttons work. */
    val canWrite: Boolean = false,
    val notice: RecordCommentNotice? = null
)

/** One record's comment thread: read when the page opens or is pulled down, and after every change. */
class RecordCommentsViewModel(
    private val comments: RecordComments,
    private val recordId: String,
    canWrite: Flow<Boolean>,
    online: Flow<Boolean>
) : ViewModel() {
    private val local = MutableStateFlow(RecordCommentsState())
    private var nextNotice = 1L
    private var reading: Job? = null

    val state: StateFlow<RecordCommentsState> = combine(local, canWrite, online) { current, write, up ->
        current.copy(canWrite = write && up)
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(STOP_TIMEOUT_MS), RecordCommentsState())

    init {
        reload()
    }

    /** Reads the thread again; a read still under way is dropped, so it cannot put back what it saw before. */
    fun reload() {
        reading?.cancel()
        reading = viewModelScope.launch {
            when (val read = comments.list(recordId)) {
                is AppResult.Success -> local.update { it.copy(comments = read.value, error = null) }
                is AppResult.Failure -> local.update { it.copy(error = read.error) }
            }
        }
    }

    fun change(change: RecordCommentChange) {
        if (local.value.busy) return
        local.update { it.copy(busy = true) }
        viewModelScope.launch {
            val notice = when (val done = comments.apply(recordId, change)) {
                is AppResult.Success -> RecordCommentNotice.Done(nextNotice++, change, change.inverse())
                is AppResult.Failure -> RecordCommentNotice.Failed(nextNotice++, done.error)
            }
            local.update { it.copy(busy = false, notice = notice) }
            reload()
        }
    }

    /** A tap on a button that cannot work now says why. */
    fun explain() {
        val why = comments.unavailable() ?: return
        local.update { it.copy(notice = RecordCommentNotice.Failed(nextNotice++, why)) }
    }

    fun undo(noticeId: Long) {
        val shown = local.value.notice as? RecordCommentNotice.Done ?: return
        if (shown.id != noticeId) return
        local.update { it.copy(notice = null) }
        shown.undo?.let(::change)
    }

    fun dismissNotice(noticeId: Long) {
        local.update { if (it.notice?.id == noticeId) it.copy(notice = null) else it }
    }
}
