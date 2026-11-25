package app.notesmcp.android.core.settings

import android.content.SharedPreferences
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

private const val KEY_LOCK = "lock_enabled"
private const val KEY_REMINDERS = "reminders_enabled"
private const val KEY_SWIPE_START = "swipe_start"
private const val KEY_SWIPE_END = "swipe_end"
private const val KEY_THIRD_TAB = "phone_third_tab"
private const val KEY_WALLPAPER = "wallpaper_colors"
private const val KEY_NOTIFIED = "reminders_notified"
private const val MAX_NOTIFIED = 200

/** The choices that live only on this phone: the app lock and due-date reminders. Never sent to the server. */
interface AppSettings {
    val lockEnabled: StateFlow<Boolean>
    val remindersEnabled: StateFlow<Boolean>

    /** What swiping a task row to the right (start to end) and to the left does. */
    val swipeStart: StateFlow<SwipeAction>
    val swipeEnd: StateFlow<SwipeAction>

    fun setSwipeStart(action: SwipeAction)

    /** The name of the screen in the phone bar's third place. */
    val phoneThirdTab: StateFlow<String>

    fun setPhoneThirdTab(key: String)

    /** Take the accent colour from the wallpaper (Android 12 and later); off by default. */
    val wallpaperColors: StateFlow<Boolean>

    fun setWallpaperColors(on: Boolean)

    fun setSwipeEnd(action: SwipeAction)

    fun setLockEnabled(enabled: Boolean)

    fun setRemindersEnabled(enabled: Boolean)

    /** Reminder keys already shown, so a task is announced once per due date. */
    fun notified(): Set<String>

    fun markNotified(keys: Collection<String>)
}

class SharedPrefsSettings(private val prefs: SharedPreferences) : AppSettings {
    private val lock = MutableStateFlow(prefs.getBoolean(KEY_LOCK, false))
    private val reminders = MutableStateFlow(prefs.getBoolean(KEY_REMINDERS, false))

    private val start =
        MutableStateFlow(SwipeAction.parse(prefs.getString(KEY_SWIPE_START, null), SwipeAction.DEFAULT_START))
    private val end =
        MutableStateFlow(SwipeAction.parse(prefs.getString(KEY_SWIPE_END, null), SwipeAction.DEFAULT_END))

    private val third = MutableStateFlow(prefs.getString(KEY_THIRD_TAB, null) ?: "UPCOMING")

    private val wallpaper = MutableStateFlow(prefs.getBoolean(KEY_WALLPAPER, false))

    override val wallpaperColors: StateFlow<Boolean> = wallpaper

    override fun setWallpaperColors(on: Boolean) {
        prefs.edit().putBoolean(KEY_WALLPAPER, on).apply()
        wallpaper.value = on
    }

    override val phoneThirdTab: StateFlow<String> = third

    override fun setPhoneThirdTab(key: String) {
        prefs.edit().putString(KEY_THIRD_TAB, key).apply()
        third.value = key
    }

    override val swipeStart: StateFlow<SwipeAction> = start
    override val swipeEnd: StateFlow<SwipeAction> = end

    override fun setSwipeStart(action: SwipeAction) {
        prefs.edit().putString(KEY_SWIPE_START, action.name).apply()
        start.value = action
    }

    override fun setSwipeEnd(action: SwipeAction) {
        prefs.edit().putString(KEY_SWIPE_END, action.name).apply()
        end.value = action
    }

    override val lockEnabled: StateFlow<Boolean> = lock
    override val remindersEnabled: StateFlow<Boolean> = reminders

    override fun setLockEnabled(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_LOCK, enabled).apply()
        lock.value = enabled
    }

    override fun setRemindersEnabled(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_REMINDERS, enabled).apply()
        reminders.value = enabled
    }

    override fun notified(): Set<String> = prefs.getStringSet(KEY_NOTIFIED, emptySet()).orEmpty().toSet()

    override fun markNotified(keys: Collection<String>) {
        // Keep the newest keys only; a set that grows forever would be a slow leak.
        val merged = (notified() + keys).toList().takeLast(MAX_NOTIFIED).toSet()
        prefs.edit().putStringSet(KEY_NOTIFIED, merged).apply()
    }
}
