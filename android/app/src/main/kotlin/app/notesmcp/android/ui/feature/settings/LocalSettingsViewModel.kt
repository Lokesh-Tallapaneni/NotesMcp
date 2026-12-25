package app.notesmcp.android.ui.feature.settings

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.lock.AppLock
import app.notesmcp.android.core.lock.AppPin
import app.notesmcp.android.core.logging.AppLog
import app.notesmcp.android.core.settings.AppSettings
import app.notesmcp.android.core.settings.SwipeAction
import java.io.IOException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn

private const val STOP_TIMEOUT_MS = 5_000L

data class LocalSettingsUiState(
    val lockEnabled: Boolean = false,
    /** The signed-in key runs agents, so the lock is on and cannot be turned off here. */
    val lockRequired: Boolean = false,
    /** False when the phone has neither a screen lock nor an app PIN, so the app lock cannot be turned on. */
    val lockAvailable: Boolean = true,
    /** The phone has no screen lock, so the app's own PIN is offered. */
    val pinOffered: Boolean = false,
    val pinSet: Boolean = false,
    val remindersEnabled: Boolean = false,
    val swipeStart: SwipeAction = SwipeAction.DEFAULT_START,
    val swipeEnd: SwipeAction = SwipeAction.DEFAULT_END,
    val wallpaperColors: Boolean = false,
    /** False before Android 12, which has no wallpaper colours to take. */
    val wallpaperAvailable: Boolean = true,
    val blackWhenDark: Boolean = false
)

sealed interface LocalSettingsEvent {
    data class SetLock(val on: Boolean) : LocalSettingsEvent

    data class SetPin(val pin: String) : LocalSettingsEvent

    data object RemovePin : LocalSettingsEvent

    data class SetReminders(val on: Boolean) : LocalSettingsEvent

    /** A choice picked from a swipe row's list. */
    data class SetSwipeStart(val action: SwipeAction) : LocalSettingsEvent

    data class SetSwipeEnd(val action: SwipeAction) : LocalSettingsEvent

    data class SetWallpaperColors(val on: Boolean) : LocalSettingsEvent

    data class SetBlackWhenDark(val on: Boolean) : LocalSettingsEvent

    /** Asks the launcher to place the Today widget; the screen does this because it needs a Context. */
    data object AddWidget : LocalSettingsEvent
}

/** The choices that stay on this phone: the app lock and its PIN, reminders, swipes and colours. */
class LocalSettingsViewModel(
    private val settings: AppSettings,
    private val appLock: AppLock,
    private val applyReminders: (Boolean) -> Unit,
    private val canAuthenticate: () -> Boolean,
    private val appPin: AppPin
) : ViewModel() {
    private val pinSet = MutableStateFlow(appPin.isSet)

    val state: StateFlow<LocalSettingsUiState> = combine(
        settings.lockEnabled,
        settings.lockRequired,
        pinSet,
        settings.remindersEnabled,
        settings.swipeStart,
        settings.swipeEnd,
        settings.wallpaperColors,
        settings.blackWhenDark
    ) { values ->
        val screenLock = canAuthenticate()
        val pin = values[2] as Boolean
        LocalSettingsUiState(
            lockEnabled = values[0] as Boolean,
            lockRequired = values[1] as Boolean,
            lockAvailable = screenLock || pin,
            pinOffered = !screenLock || pin,
            pinSet = pin,
            remindersEnabled = values[3] as Boolean,
            swipeStart = values[4] as SwipeAction,
            swipeEnd = values[5] as SwipeAction,
            wallpaperColors = values[6] as Boolean,
            wallpaperAvailable = android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.S,
            blackWhenDark = values[7] as Boolean
        )
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(STOP_TIMEOUT_MS), LocalSettingsUiState())

    fun onEvent(event: LocalSettingsEvent) {
        when (event) {
            is LocalSettingsEvent.SetLock -> setLock(event.on)
            is LocalSettingsEvent.SetPin -> if (changePin { appPin.set(event.pin) }) pinSet.value = true
            LocalSettingsEvent.RemovePin -> removePin()
            is LocalSettingsEvent.SetSwipeStart -> settings.setSwipeStart(event.action)
            LocalSettingsEvent.AddWidget -> Unit
            is LocalSettingsEvent.SetWallpaperColors -> settings.setWallpaperColors(event.on)
            is LocalSettingsEvent.SetBlackWhenDark -> settings.setBlackWhenDark(event.on)
            is LocalSettingsEvent.SetSwipeEnd -> settings.setSwipeEnd(event.action)
            is LocalSettingsEvent.SetReminders -> {
                settings.setRemindersEnabled(event.on)
                applyReminders(event.on)
            }
        }
    }

    /** Never leaves a lock that is on with no way to open it: the lock goes off with the PIN, unless required. */
    private fun removePin() {
        if (settings.lockRequired.value && !canAuthenticate()) return
        if (!changePin { appPin.clear() }) return
        pinSet.value = false
        if (!canAuthenticate()) setLock(false)
    }

    /** False when the change could not be kept on the phone; the screen then still shows the PIN as it was. */
    private fun changePin(change: () -> Unit): Boolean = try {
        change()
        true
    } catch (e: IOException) {
        AppLog.error("the app PIN could not be saved", e)
        false
    }

    private fun setLock(on: Boolean) {
        // Never turn the lock on with no screen lock and no app PIN to open it: that would lock the user out.
        if (on && !canAuthenticate() && !appPin.isSet) return
        settings.setLockEnabled(on)
        appLock.onSettingChanged()
    }
}
