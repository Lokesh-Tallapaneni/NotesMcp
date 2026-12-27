package app.notesmcp.android.core.settings

import android.content.SharedPreferences
import kotlinx.coroutines.flow.StateFlow

/**
 * The settings as one account sees them: the lock, reminders, swipes and theme are the [phone]'s, while the bar's
 * tabs, the recents and which notifications were shown are the account's own, kept in [prefs].
 */
class AccountSettings(phone: AppSettings, prefs: SharedPreferences) : AppSettings by phone {
    private val own = SharedPrefsSettings(prefs)

    override val phoneTabs: StateFlow<List<String>> get() = own.phoneTabs

    override fun setPhoneTabs(tabs: List<String>) = own.setPhoneTabs(tabs)

    override val recentSearches: StateFlow<List<String>> get() = own.recentSearches

    override fun setRecentSearches(searches: List<String>) = own.setRecentSearches(searches)

    override val recentProjects: StateFlow<List<String>> get() = own.recentProjects

    override fun setRecentProjects(ids: List<String>) = own.setRecentProjects(ids)

    override fun notified(): Set<String> = own.notified()

    override fun markNotified(keys: Collection<String>) = own.markNotified(keys)

    override fun forgetNotified() = own.forgetNotified()
}
