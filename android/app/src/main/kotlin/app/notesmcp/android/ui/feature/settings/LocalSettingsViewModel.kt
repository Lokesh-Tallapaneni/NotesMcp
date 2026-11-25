package app.notesmcp.android.ui.feature.settings

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.lock.AppLock
import app.notesmcp.android.core.settings.AppSettings
import app.notesmcp.android.core.settings.SwipeAction
import app.notesmcp.android.ui.navigation.Destination
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn

private const val STOP_TIMEOUT_MS = 5_000L

data class LocalSettingsUiState(
    val lockEnabled: Boolean = false,
    /** False when the phone has no screen lock set, so the app lock cannot be turned on. */
    val lockAvailable: Boolean = true,
    val remindersEnabled: Boolean = false,
    val swipeStart: SwipeAction = SwipeAction.DEFAULT_START,
    val swipeEnd: SwipeAction = SwipeAction.DEFAULT_END,
    val phoneThird: String = "UPCOMING",
    val wallpaperColors: Boolean = false,
    /** False before Android 12, which has no wallpaper colours to take. */
    val wallpaperAvailable: Boolean = true
)

sealed interface LocalSettingsEvent {
    data class SetLock(val on: Boolean) : LocalSettingsEvent

    data class SetReminders(val on: Boolean) : LocalSettingsEvent

    /** Tapping a swipe setting moves it to the next choice. */
    data object CycleSwipeStart : LocalSettingsEvent

    data object CycleSwipeEnd : LocalSettingsEvent

    /** Tapping the third phone tab setting moves to the next choice. */
    data object CyclePhoneThirdTab : LocalSettingsEvent

    data class SetWallpaperColors(val on: Boolean) : LocalSettingsEvent

    /** Asks the launcher to place the Today widget; the screen does this because it needs a Context. */
    data object AddWidget : LocalSettingsEvent
}

/** The two choices that stay on this phone: the app lock and due-date reminders. */
class LocalSettingsViewModel(
    private val settings: AppSettings,
    private val appLock: AppLock,
    private val applyReminders: (Boolean) -> Unit,
    private val canAuthenticate: () -> Boolean
) : ViewModel() {
    val state: StateFlow<LocalSettingsUiState> = combine(
        settings.lockEnabled,
        settings.remindersEnabled,
        settings.swipeStart,
        settings.swipeEnd,
        settings.phoneThirdTab,
        settings.wallpaperColors
    ) { values ->
        LocalSettingsUiState(
            lockEnabled = values[0] as Boolean,
            lockAvailable = canAuthenticate(),
            remindersEnabled = values[1] as Boolean,
            swipeStart = values[2] as SwipeAction,
            swipeEnd = values[3] as SwipeAction,
            phoneThird = values[4] as String,
            wallpaperColors = values[5] as Boolean,
            wallpaperAvailable = android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.S
        )
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(STOP_TIMEOUT_MS), LocalSettingsUiState())

    fun onEvent(event: LocalSettingsEvent) {
        when (event) {
            is LocalSettingsEvent.SetLock -> setLock(event.on)
            LocalSettingsEvent.CycleSwipeStart -> settings.setSwipeStart(settings.swipeStart.value.next())
            LocalSettingsEvent.AddWidget -> Unit
            is LocalSettingsEvent.SetWallpaperColors -> settings.setWallpaperColors(event.on)
            LocalSettingsEvent.CyclePhoneThirdTab ->
                settings.setPhoneThirdTab(nextThirdTab(settings.phoneThirdTab.value))
            LocalSettingsEvent.CycleSwipeEnd -> settings.setSwipeEnd(settings.swipeEnd.value.next())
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

/** The phone bar's third-place choice after [current], wrapping around the allowed screens. */
internal fun nextThirdTab(current: String): String {
    val choices = Destination.THIRD_TAB_CHOICES
    val at = choices.indexOf(Destination.thirdTabOf(current))
    return choices[(at + 1) % choices.size].name
}
