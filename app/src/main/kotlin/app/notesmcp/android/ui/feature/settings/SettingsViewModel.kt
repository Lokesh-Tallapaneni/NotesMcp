package app.notesmcp.android.ui.feature.settings

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.data.repository.SessionRepository
import app.notesmcp.android.data.repository.SignOut
import app.notesmcp.android.domain.model.Account
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

private const val STOP_TIMEOUT_MS = 5_000L

data class SettingsUiState(
    val account: Account? = null,
    /** Set when the server's time zone differs from the phone's, so dates may not match the clock on the wall. */
    val timezoneMismatch: TimezoneMismatch? = null,
    val confirmingSignOut: Boolean = false
)

data class TimezoneMismatch(val server: String, val device: String)

sealed interface SettingsUiEvent {
    data object AskSignOut : SettingsUiEvent

    data object DismissSignOut : SettingsUiEvent

    data object ConfirmSignOut : SettingsUiEvent
}

class SettingsViewModel(
    session: SessionRepository,
    private val signOut: SignOut,
    private val deviceTimezone: () -> String
) : ViewModel() {
    private val confirming = MutableStateFlow(false)

    val state: StateFlow<SettingsUiState> = combine(session.account, confirming) { account, asking ->
        SettingsUiState(account, mismatchFor(account), asking)
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(STOP_TIMEOUT_MS), SettingsUiState())

    fun onEvent(event: SettingsUiEvent) {
        when (event) {
            SettingsUiEvent.AskSignOut -> confirming.value = true
            SettingsUiEvent.DismissSignOut -> confirming.value = false
            SettingsUiEvent.ConfirmSignOut -> viewModelScope.launch {
                signOut()
                confirming.update { false }
            }
        }
    }

    private fun mismatchFor(account: Account?): TimezoneMismatch? {
        val server = account?.serverTimezone ?: return null
        val device = deviceTimezone()
        return if (server == device) null else TimezoneMismatch(server, device)
    }
}
