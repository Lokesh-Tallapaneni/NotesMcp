package app.notesmcp.android.core.settings

import android.content.SharedPreferences
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

private const val KEY_LOCK = "lock_enabled"
private const val KEY_REMINDERS = "reminders_enabled"
private const val KEY_NOTIFIED = "reminders_notified"
private const val MAX_NOTIFIED = 200

/** The choices that live only on this phone: the app lock and due-date reminders. Never sent to the server. */
interface AppSettings {
    val lockEnabled: StateFlow<Boolean>
    val remindersEnabled: StateFlow<Boolean>

    fun setLockEnabled(enabled: Boolean)

    fun setRemindersEnabled(enabled: Boolean)

    /** Reminder keys already shown, so a task is announced once per due date. */
    fun notified(): Set<String>

    fun markNotified(keys: Collection<String>)
}

class SharedPrefsSettings(private val prefs: SharedPreferences) : AppSettings {
    private val lock = MutableStateFlow(prefs.getBoolean(KEY_LOCK, false))
    private val reminders = MutableStateFlow(prefs.getBoolean(KEY_REMINDERS, false))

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
