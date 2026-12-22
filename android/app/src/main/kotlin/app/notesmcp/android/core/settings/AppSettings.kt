package app.notesmcp.android.core.settings

import android.content.SharedPreferences
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged

private const val KEY_LOCK = "lock_enabled"
private const val KEY_LOCK_REQUIRED = "lock_required"
private const val KEY_REMINDERS = "reminders_enabled"
private const val KEY_SWIPE_START = "swipe_start"
private const val KEY_SWIPE_END = "swipe_end"

/** Written by older versions that let the phone bar's third tab be chosen; the bar is fixed now. */
private const val RETIRED_KEY_THIRD_TAB = "phone_third_tab"
private const val KEY_WALLPAPER = "wallpaper_colors"
private const val KEY_BLACK = "black_when_dark"
private const val KEY_PALETTE = "palette"
private const val KEY_PHONE_TABS = "phone_tabs"
private const val KEY_RECENT_SEARCHES = "recent_searches"
private const val KEY_RECENT_PROJECTS = "recent_projects"
private const val RECENT_SEPARATOR = "\n"
private const val KEY_NOTIFIED = "reminders_notified"

// Newest last, so trimming drops the ones notified longest ago (a string set has no order).
private const val KEY_NOTIFIED_ORDER = "reminders_notified_order"
private const val NOTIFIED_SEPARATOR = "\n"
private const val MAX_NOTIFIED = 200

/** This phone's copy of the palette chosen for every device, so the app opens in it offline. */
interface PaletteStore {
    val palette: StateFlow<Palette>

    fun setPalette(palette: Palette)
}

/** This phone's copy of the bar tabs chosen for every device, by their wire names, so the bar draws offline. */
interface PhoneTabsStore {
    val phoneTabs: StateFlow<List<String>>

    fun setPhoneTabs(tabs: List<String>)
}

/**
 * The choices kept on this phone: the app lock, reminders, swipes and recents are never sent to the server; the
 * palette and the bar's tabs are copies of the server's choice.
 */
interface AppSettings :
    PaletteStore,
    PhoneTabsStore {
    val lockEnabled: StateFlow<Boolean>

    /** The signed-in key can run agents, so the app lock is on whatever [lockEnabled] says. */
    val lockRequired: StateFlow<Boolean>
    val remindersEnabled: StateFlow<Boolean>

    /** What swiping a task row to the right (start to end) and to the left does. */
    val swipeStart: StateFlow<SwipeAction>
    val swipeEnd: StateFlow<SwipeAction>

    fun setSwipeStart(action: SwipeAction)

    /** Take the accent colour from the wallpaper (Android 12 and later); off by default. */
    val wallpaperColors: StateFlow<Boolean>

    fun setWallpaperColors(on: Boolean)

    /** Dark mode on a black page, for OLED screens; this phone only, off by default. */
    val blackWhenDark: StateFlow<Boolean>

    fun setBlackWhenDark(on: Boolean)

    fun setSwipeEnd(action: SwipeAction)

    fun setLockEnabled(enabled: Boolean)

    fun setLockRequired(required: Boolean)

    fun setRemindersEnabled(enabled: Boolean)

    /** What was searched lately, newest first; kept on this phone only. */
    val recentSearches: StateFlow<List<String>>

    fun setRecentSearches(searches: List<String>)

    /** Project ids picked lately, newest first; kept on this phone only. */
    val recentProjects: StateFlow<List<String>>

    fun setRecentProjects(ids: List<String>)

    /** Notification keys already shown, so a task is announced once per due date and a chat once per activity. */
    fun notified(): Set<String>

    fun markNotified(keys: Collection<String>)

    /** Drops the shown-reminder keys (sign-out: they name the old server's tasks). */
    fun forgetNotified()
}

class SharedPrefsSettings(private val prefs: SharedPreferences) : AppSettings {
    init {
        // A setting that no longer exists is removed once, so it does not linger in the preferences file.
        if (prefs.contains(RETIRED_KEY_THIRD_TAB)) prefs.edit().remove(RETIRED_KEY_THIRD_TAB).apply()
    }

    private val lock = MutableStateFlow(prefs.getBoolean(KEY_LOCK, false))
    private val lockNeeded = MutableStateFlow(prefs.getBoolean(KEY_LOCK_REQUIRED, false))
    private val reminders = MutableStateFlow(prefs.getBoolean(KEY_REMINDERS, false))

    private val start =
        MutableStateFlow(SwipeAction.parse(prefs.getString(KEY_SWIPE_START, null), SwipeAction.DEFAULT_START))
    private val end =
        MutableStateFlow(SwipeAction.parse(prefs.getString(KEY_SWIPE_END, null), SwipeAction.DEFAULT_END))

    private val wallpaper = MutableStateFlow(prefs.getBoolean(KEY_WALLPAPER, false))
    private val black = MutableStateFlow(prefs.getBoolean(KEY_BLACK, false))

    private val chosenPalette = MutableStateFlow(Palette.parse(prefs.getString(KEY_PALETTE, null)))

    override val palette: StateFlow<Palette> = chosenPalette

    override fun setPalette(palette: Palette) {
        prefs.edit().putString(KEY_PALETTE, palette.wire).apply()
        chosenPalette.value = palette
    }

    private val chosenTabs = MutableStateFlow(PhoneTabs.parse(prefs.getString(KEY_PHONE_TABS, null)))

    override val phoneTabs: StateFlow<List<String>> = chosenTabs

    override fun setPhoneTabs(tabs: List<String>) {
        prefs.edit().putString(KEY_PHONE_TABS, PhoneTabs.format(tabs)).apply()
        chosenTabs.value = tabs
    }

    override val wallpaperColors: StateFlow<Boolean> = wallpaper

    override fun setWallpaperColors(on: Boolean) {
        prefs.edit().putBoolean(KEY_WALLPAPER, on).apply()
        wallpaper.value = on
    }

    override val blackWhenDark: StateFlow<Boolean> = black

    override fun setBlackWhenDark(on: Boolean) {
        prefs.edit().putBoolean(KEY_BLACK, on).apply()
        black.value = on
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

    override val lockRequired: StateFlow<Boolean> = lockNeeded

    override fun setLockRequired(required: Boolean) {
        prefs.edit().putBoolean(KEY_LOCK_REQUIRED, required).apply()
        lockNeeded.value = required
    }

    override fun setRemindersEnabled(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_REMINDERS, enabled).apply()
        reminders.value = enabled
    }

    private val recent = MutableStateFlow(
        prefs.getString(KEY_RECENT_SEARCHES, null).orEmpty().split(RECENT_SEPARATOR).filter { it.isNotBlank() }
    )

    override val recentSearches: StateFlow<List<String>> = recent

    override fun setRecentSearches(searches: List<String>) {
        prefs.edit().putString(KEY_RECENT_SEARCHES, searches.joinToString(RECENT_SEPARATOR)).apply()
        recent.value = searches
    }

    private val recentProject = MutableStateFlow(
        prefs.getString(KEY_RECENT_PROJECTS, null).orEmpty().split(RECENT_SEPARATOR).filter { it.isNotBlank() }
    )

    override val recentProjects: StateFlow<List<String>> = recentProject

    override fun setRecentProjects(ids: List<String>) {
        prefs.edit().putString(KEY_RECENT_PROJECTS, ids.joinToString(RECENT_SEPARATOR)).apply()
        recentProject.value = ids
    }

    override fun notified(): Set<String> = notifiedInOrder().toSet()

    override fun markNotified(keys: Collection<String>) {
        val kept = keepNewestNotified(notifiedInOrder(), keys)
        prefs.edit().putString(KEY_NOTIFIED_ORDER, kept.joinToString(NOTIFIED_SEPARATOR)).remove(KEY_NOTIFIED).apply()
    }

    /** Oldest first; a phone that kept the older unordered set reads it once, in no particular order. */
    private fun notifiedInOrder(): List<String> =
        prefs.getString(KEY_NOTIFIED_ORDER, null)?.split(NOTIFIED_SEPARATOR)?.filter { it.isNotEmpty() }
            ?: prefs.getStringSet(KEY_NOTIFIED, emptySet()).orEmpty().toList()

    override fun forgetNotified() {
        prefs.edit().remove(KEY_NOTIFIED).remove(KEY_NOTIFIED_ORDER).apply()
    }
}

/** The app is locked: the person turned the lock on, or the signed-in key runs agents and requires it. */
fun appLocked(lockEnabled: Flow<Boolean>, lockRequired: Flow<Boolean>): Flow<Boolean> =
    combine(lockEnabled, lockRequired) { enabled, required -> enabled || required }.distinctUntilChanged()

/** [appLocked] for these settings, as a flow. */
fun AppSettings.appLocked(): Flow<Boolean> = appLocked(lockEnabled, lockRequired)

/** [appLocked] for these settings, now. */
val AppSettings.isAppLocked: Boolean get() = lockEnabled.value || lockRequired.value

/**
 * The notified keys after [added]: newest last, a key notified again moving to the end, and only the [max] most
 * recently notified kept, so the cap drops the ones notified longest ago rather than arbitrary ones.
 */
internal fun keepNewestNotified(old: List<String>, added: Collection<String>, max: Int = MAX_NOTIFIED): List<String> =
    (old.filterNot { it in added } + added.distinct()).takeLast(max)
