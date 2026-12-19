package app.notesmcp.android.ui.feature.queue

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.outbox.DiscardHold
import app.notesmcp.android.data.outbox.OutboxRepository
import app.notesmcp.android.domain.outbox.CheckOutcome
import app.notesmcp.android.domain.outbox.OutboxAction
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

private const val STOP_TIMEOUT_MS = 5_000L

data class QueueUiState(
    val actions: List<OutboxAction> = emptyList(),
    /** The answer to the last "Check", shown once. */
    val checkOutcome: CheckOutcome? = null,
    val checkError: AppError? = null,
    /** The change just discarded, offered back with Undo until it is dropped. */
    val discarded: Discarded? = null
)

data class Discarded(val id: Long, val title: String, val localRef: String? = null)

sealed interface QueueEvent {
    data class Retry(val id: Long) : QueueEvent

    data class Discard(val id: Long) : QueueEvent

    data class UndoDiscard(val id: Long) : QueueEvent

    data object DismissDiscarded : QueueEvent

    data class Check(val id: Long) : QueueEvent

    data class SendAnyway(val id: Long) : QueueEvent

    data class CompleteAnyway(val id: Long) : QueueEvent

    data class ApplyAnyway(val id: Long) : QueueEvent

    data class CreateWithoutProject(val id: Long) : QueueEvent

    data class Rename(val localRef: String, val title: String) : QueueEvent

    data object DismissMessage : QueueEvent
}

/** The "Waiting to send" list: every create not confirmed by the server, and what to do about the stuck ones. */
class QueueViewModel(private val outbox: OutboxRepository, private val discards: DiscardHold) : ViewModel() {
    private val message = MutableStateFlow<Pair<CheckOutcome?, AppError?>>(null to null)
    private val discarded = MutableStateFlow<Discarded?>(null)

    val state: StateFlow<QueueUiState> = combine(
        outbox.actions,
        discards.held,
        message,
        discarded
    ) { actions, held, (outcome, error), last ->
        QueueUiState(actions.filterNot { it.id in held }, outcome, error, last)
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(STOP_TIMEOUT_MS), QueueUiState())

    fun onEvent(event: QueueEvent) {
        if (onDiscardEvent(event)) return
        viewModelScope.launch {
            when (event) {
                is QueueEvent.Retry -> outbox.retry(event.id)
                is QueueEvent.Discard, is QueueEvent.UndoDiscard, QueueEvent.DismissDiscarded -> Unit
                is QueueEvent.SendAnyway -> outbox.sendAnyway(event.id)
                is QueueEvent.CompleteAnyway -> outbox.completeAnyway(event.id)
                is QueueEvent.ApplyAnyway -> outbox.applyAnyway(event.id)
                is QueueEvent.CreateWithoutProject -> outbox.createWithoutProject(event.id)
                is QueueEvent.Rename -> outbox.renamePending(event.localRef, event.title)
                is QueueEvent.Check -> check(event.id)
                QueueEvent.DismissMessage -> message.update { null to null }
            }
        }
    }

    private suspend fun check(id: Long) {
        when (val result = outbox.check(id)) {
            is AppResult.Success -> message.update { result.value to null }
            is AppResult.Failure -> message.update { null to result.error }
        }
    }

    /** Discard, its Undo and its toast closing; true when [event] was one of them. */
    private fun onDiscardEvent(event: QueueEvent): Boolean {
        when (event) {
            is QueueEvent.Discard -> discard(event.id)
            is QueueEvent.UndoDiscard -> {
                discards.undo(event.id)
                discarded.update { null }
            }
            QueueEvent.DismissDiscarded -> discarded.update { null }
            else -> return false
        }
        return true
    }

    private fun discard(id: Long) {
        val action = state.value.actions.firstOrNull { it.id == id } ?: return
        discards.hold(id)
        discarded.update { Discarded(id, action.title, action.localRef) }
    }
}
