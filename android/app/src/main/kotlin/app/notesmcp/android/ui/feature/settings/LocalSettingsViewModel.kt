package app.notesmcp.android.ui.feature.settings

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.lock.AppLock
import app.notesmcp.android.core.settings.AppSettings
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn

private const val STOP_TIMEOUT_MS = 5_000L

data class LocalSettingsUiState(
    val lockEnabled: Boolean = false,
    /** False when the phone has no screen lock set, so the app lock cannot be turned on. */
    val lockAvailable: Boolean = true,
    val remindersEnabled: Boolean = false
)

sealed interface LocalSettingsEvent {
    data class SetLock(val on: Boolean) : LocalSettingsEvent

    data class SetReminders(val on: Boolean) : LocalSettingsEvent
}

/** The two choices that stay on this phone: the app lock and due-date reminders. */
class LocalSettingsViewModel(
    private val settings: AppSettings,
    private val appLock: AppLock,
    private val applyReminders: (Boolean) -> Unit,
    private val canAuthenticate: () -> Boolean
) : ViewModel() {
    val state: StateFlow<LocalSettingsUiState> = combine(settings.lockEnabled, settings.remindersEnabled) { lock, rem ->
        LocalSettingsUiState(lock, canAuthenticate(), rem)
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(STOP_TIMEOUT_MS), LocalSettingsUiState())

    fun onEvent(event: LocalSettingsEvent) {
        when (event) {
            is LocalSettingsEvent.SetLock -> setLock(event.on)
            is LocalSettingsEvent.SetReminders -> {
                settings.setRemindersEnabled(event.on)
                applyReminders(event.on)
            }
        }
    }

    private fun setLock(on: Boolean) {
        // Never turn the lock on when the phone cannot ask for a screen lock: that would lock the user out.
        if (on && !canAuthenticate()) return
        settings.setLockEnabled(on)
        appLock.onSettingChanged()
    }
}
