package app.notesmcp.android.ui.feature.connect

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.data.repository.ConnectFailure
import app.notesmcp.android.data.repository.ConnectOutcome
import app.notesmcp.android.data.repository.ConnectProgress
import app.notesmcp.android.data.repository.ConnectStep
import app.notesmcp.android.data.repository.SessionRepository
import app.notesmcp.android.data.repository.SignInOutcome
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
            is ConnectUiEvent.AddressChanged -> mutableState.update {
                it.copy(address = event.value, addressMissing = false, failure = null, signedInKey = null)
            }
            is ConnectUiEvent.UsePassword -> mutableState.update { it.copy(usePassword = event.value, failure = null) }
            // A key the server made is kept only for a retry of the same sign-in; a changed one signs in again.
            is ConnectUiEvent.PasswordChanged -> mutableState.update {
                it.copy(password = event.value, passwordMissing = false, failure = null, signedInKey = null)
            }
            is ConnectUiEvent.CodeChanged -> mutableState.update {
                it.copy(code = event.value, codeMissing = false, failure = null, signedInKey = null)
            }
            is ConnectUiEvent.RunAgentsChanged ->
                mutableState.update { it.copy(runAgents = event.value, signedInKey = null) }
            is ConnectUiEvent.KeyChanged ->
                mutableState.update { it.copy(key = event.value, keyMissing = false, failure = null) }
            ConnectUiEvent.ToggleKeyVisible -> mutableState.update { it.copy(keyVisible = !it.keyVisible) }
            is ConnectUiEvent.AllowInsecureChanged -> mutableState.update { it.copy(allowInsecure = event.value) }
            ConnectUiEvent.Submit -> submit(discardUnsent = false)
            is ConnectUiEvent.Prefill -> prefill(event)
            ConnectUiEvent.ConfirmDiscard -> {
                mutableState.update { it.copy(confirmDiscard = null) }
                submit(discardUnsent = true)
            }
            ConnectUiEvent.CancelDiscard -> mutableState.update { it.copy(confirmDiscard = null) }
        }
    }

    private fun prefill(event: ConnectUiEvent.Prefill) {
        if (mutableState.value.working) return
        mutableState.update {
            val address = event.address ?: it.address
            it.copy(
                address = address,
                key = event.key ?: it.key,
                failure = null,
                usePassword = false,
                // A key this server made never goes to another one.
                signedInKey = if (address == it.address) it.signedInKey else null
            )
        }
        if (event.connectNow && event.address != null && event.key != null) submit(discardUnsent = false)
    }

    private fun submit(discardUnsent: Boolean) {
        val current = mutableState.value
        if (current.working) return
        if (current.usePassword) {
            val signedIn = current.signedInKey
            if (signedIn == null) signInThenConnect(current) else connectWith(current, signedIn, discardUnsent)
            return
        }
        val addressMissing = current.address.isBlank()
        val keyMissing = current.key.isBlank()
        if (addressMissing || keyMissing) {
            mutableState.update { it.copy(addressMissing = addressMissing, keyMissing = keyMissing) }
            return
        }
        connectWith(current, current.key, discardUnsent)
    }

    private fun signInThenConnect(current: ConnectUiState) {
        val addressMissing = current.address.isBlank()
        val passwordMissing = current.password.isEmpty()
        val codeMissing = current.code.isBlank()
        if (addressMissing || passwordMissing || codeMissing) {
            mutableState.update {
                it.copy(addressMissing = addressMissing, passwordMissing = passwordMissing, codeMissing = codeMissing)
            }
            return
        }
        mutableState.update { freshRun(it) }
        viewModelScope.launch {
            val outcome = session.signIn(
                current.address,
                current.password,
                current.code,
                current.runAgents,
                current.allowInsecure
            )
            when (outcome) {
                is SignInOutcome.Failed -> mutableState.update { it.withFailure(outcome.failure) }
                is SignInOutcome.Key -> {
                    mutableState.update { it.copy(signedInKey = outcome.key, code = "", working = false) }
                    connectWith(current, outcome.key, discardUnsent = false)
                }
            }
        }
    }

    private fun connectWith(current: ConnectUiState, key: String, discardUnsent: Boolean) {
        mutableState.update { freshRun(it) }
        viewModelScope.launch {
            val progress = ConnectProgress { step -> mutableState.update { it.withStepDone(step) } }
            val outcome = session.connect(current.address, key, current.allowInsecure, discardUnsent, progress)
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
        // The step list follows a key being checked; a bad address or a refused sign-in never got that far.
        steps = if (failure.beforeTheKey()) {
            ConnectStep.entries.map { StepState(it, StepStatus.PENDING) }
        } else {
            steps.map { if (it.status == StepStatus.RUNNING) it.copy(status = StepStatus.FAILED) else it }
        }
    )

    private fun ConnectFailure.beforeTheKey(): Boolean = this is ConnectFailure.BadAddress ||
        this is ConnectFailure.SignInRefused ||
        this is ConnectFailure.SignInNotSetUp
}
