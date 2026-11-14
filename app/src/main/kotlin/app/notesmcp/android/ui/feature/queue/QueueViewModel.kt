package app.notesmcp.android.ui.feature.queue

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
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
    val checkError: AppError? = null
)

sealed interface QueueEvent {
    data class Retry(val id: Long) : QueueEvent

    data class Discard(val id: Long) : QueueEvent

    data class Check(val id: Long) : QueueEvent

    data class SendAnyway(val id: Long) : QueueEvent

    data class CreateWithoutProject(val id: Long) : QueueEvent

    data class Rename(val localRef: String, val title: String) : QueueEvent

    data object DismissMessage : QueueEvent
}

/** The "Waiting to send" list: every create not confirmed by the server, and what to do about the stuck ones. */
class QueueViewModel(private val outbox: OutboxRepository) : ViewModel() {
    private val message = MutableStateFlow<Pair<CheckOutcome?, AppError?>>(null to null)

    val state: StateFlow<QueueUiState> = combine(outbox.actions, message) { actions, (outcome, error) ->
        QueueUiState(actions, outcome, error)
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(STOP_TIMEOUT_MS), QueueUiState())

    fun onEvent(event: QueueEvent) {
        viewModelScope.launch {
            when (event) {
                is QueueEvent.Retry -> outbox.retry(event.id)
                is QueueEvent.Discard -> outbox.discard(event.id)
                is QueueEvent.SendAnyway -> outbox.sendAnyway(event.id)
                is QueueEvent.CreateWithoutProject -> outbox.createWithoutProject(event.id)
                is QueueEvent.Rename -> outbox.renamePending(event.localRef, event.title)
                is QueueEvent.Check -> when (val result = outbox.check(event.id)) {
                    is AppResult.Success -> message.update { result.value to null }
                    is AppResult.Failure -> message.update { null to result.error }
                }
                QueueEvent.DismissMessage -> message.update { null to null }
            }
        }
    }
}
