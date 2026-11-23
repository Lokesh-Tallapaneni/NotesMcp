package app.notesmcp.android.ui.feature.connect

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.data.repository.ConnectFailure
import app.notesmcp.android.data.repository.ConnectOutcome
import app.notesmcp.android.data.repository.ConnectProgress
import app.notesmcp.android.data.repository.ConnectStep
import app.notesmcp.android.data.repository.SessionRepository
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

/**
 * Runs the connection test and reports each step. When it passes, the session repository publishes the new
 * account and the app moves on by itself; this view model has nothing to navigate.
 */
class ConnectViewModel(private val session: SessionRepository, initialAddress: String = "") : ViewModel() {
    private val mutableState = MutableStateFlow(ConnectUiState(address = initialAddress))
    val state: StateFlow<ConnectUiState> = mutableState

    fun onEvent(event: ConnectUiEvent) {
        when (event) {
            is ConnectUiEvent.AddressChanged ->
                mutableState.update { it.copy(address = event.value, addressMissing = false, failure = null) }
            is ConnectUiEvent.KeyChanged ->
                mutableState.update { it.copy(key = event.value, keyMissing = false, failure = null) }
            ConnectUiEvent.ToggleKeyVisible -> mutableState.update { it.copy(keyVisible = !it.keyVisible) }
            is ConnectUiEvent.AllowInsecureChanged -> mutableState.update { it.copy(allowInsecure = event.value) }
            ConnectUiEvent.Submit -> submit(discardUnsent = false)
            is ConnectUiEvent.Prefill -> mutableState.update {
                if (it.working) {
                    it
                } else {
                    it.copy(address = event.address ?: it.address, key = event.key ?: it.key, failure = null)
                }
            }
            ConnectUiEvent.ConfirmDiscard -> {
                mutableState.update { it.copy(confirmDiscard = null) }
                submit(discardUnsent = true)
            }
            ConnectUiEvent.CancelDiscard -> mutableState.update { it.copy(confirmDiscard = null) }
        }
    }

    private fun submit(discardUnsent: Boolean) {
        val current = mutableState.value
        if (current.working) return
        val addressMissing = current.address.isBlank()
        val keyMissing = current.key.isBlank()
        if (addressMissing || keyMissing) {
            mutableState.update { it.copy(addressMissing = addressMissing, keyMissing = keyMissing) }
            return
        }
        mutableState.update { freshRun(it) }
        viewModelScope.launch {
            val progress = ConnectProgress { step -> mutableState.update { it.withStepDone(step) } }
            val outcome = session.connect(current.address, current.key, current.allowInsecure, discardUnsent, progress)
            when (outcome) {
                is ConnectOutcome.Failed -> mutableState.update { it.withFailure(outcome.failure) }
                is ConnectOutcome.Connected -> mutableState.update { it.copy(working = false) }
                is ConnectOutcome.ConfirmDiscard ->
                    mutableState.update { it.copy(working = false, confirmDiscard = outcome.unsent) }
            }
        }
    }

    private fun freshRun(state: ConnectUiState) = state.copy(
        working = true,
        failure = null,
        steps = ConnectStep.entries.mapIndexed { index, step ->
            StepState(step, if (index == 0) StepStatus.RUNNING else StepStatus.PENDING)
        }
    )

    private fun ConnectUiState.withStepDone(done: ConnectStep): ConnectUiState {
        val next = ConnectStep.entries.getOrNull(done.ordinal + 1)
        return copy(
            steps = steps.map { stepState ->
                when (stepState.step) {
                    done -> stepState.copy(status = StepStatus.DONE)
                    next -> stepState.copy(status = StepStatus.RUNNING)
                    else -> stepState
                }
            }
        )
    }

    private fun ConnectUiState.withFailure(failure: ConnectFailure) = copy(
        working = false,
        failure = failure,
        steps = if (failure is ConnectFailure.BadAddress) {
            ConnectStep.entries.map { StepState(it, StepStatus.PENDING) }
        } else {
            steps.map { if (it.status == StepStatus.RUNNING) it.copy(status = StepStatus.FAILED) else it }
        }
    )
}
