package app.notesmcp.android.di

import android.content.Context
import androidx.glance.appwidget.updateAll
import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.dispatchers.DefaultAppDispatchers
import app.notesmcp.android.core.lock.AppLock
import app.notesmcp.android.core.lock.AppPin
import app.notesmcp.android.core.lock.EncryptedPinStore
import app.notesmcp.android.core.lock.followLockRequirement
import app.notesmcp.android.core.settings.AppSettings
import app.notesmcp.android.core.settings.SharedPrefsSettings
import app.notesmcp.android.core.settings.appLocked
import app.notesmcp.android.core.settings.isAppLocked
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.core.time.SystemAppClock
import app.notesmcp.android.data.reminder.AgentChatNotifier
import app.notesmcp.android.data.reminder.AgentChatScheduler
import app.notesmcp.android.data.reminder.AgentRunNotifier
import app.notesmcp.android.data.reminder.ReminderNotifier
import app.notesmcp.android.data.reminder.ReminderScheduler
import app.notesmcp.android.data.remote.createHttpClient
import app.notesmcp.android.domain.format.AccountNames
import app.notesmcp.android.domain.link.DeepLink
import app.notesmcp.android.domain.model.Account
import app.notesmcp.android.widget.TodayWidget
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.flatMapLatest
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch

/**
 * What the phone owns whichever account is open: the lock, the theme and other settings, the notifiers and jobs, and
 * what a link or another app asked to open. An account's own objects are in [AccountContainer]. Wiring only.
 */
@OptIn(ExperimentalCoroutinesApi::class)
class AppContainer(context: Context) {
    val appContext: Context = context.applicationContext

    /** The app's coroutine dispatchers, injected wherever work must leave the main thread. */
    val dispatchers: AppDispatchers = DefaultAppDispatchers
    val clock: AppClock = SystemAppClock
    private val appScope = CoroutineScope(SupervisorJob() + dispatchers.default)

    /** One connection pool for every account; the address and key come with each request. */
    val http = createHttpClient()

    val settings: AppSettings = SharedPrefsSettings(context.getSharedPreferences("settings", Context.MODE_PRIVATE))

    /** The app's own PIN, for a phone with no screen lock. */
    val appPin: AppPin = AppPin(EncryptedPinStore(context), clock)

    val appLock: AppLock = AppLock(clock) { settings.isAppLocked }

    val reminderNotifier: ReminderNotifier = ReminderNotifier(context)
    val reminderScheduler: ReminderScheduler = ReminderScheduler(context)
    val agentChatNotifier: AgentChatNotifier = AgentChatNotifier(context)
    val agentRunNotifier: AgentRunNotifier = AgentRunNotifier(context)
    val agentChatScheduler: AgentChatScheduler = AgentChatScheduler(context)

    /** Text shared into the app, or a draft moved between accounts, waiting for the quick-add sheet to take it. */
    val sharedText = MutableStateFlow<SharedDraft?>(null)

    /** An item a link or a reminder asked to open; the shell opens it (after unlock) and clears it. */
    val openItem = MutableStateFlow<ToOpen?>(null)

    /** A chat with agents its notification asked to open; the shell opens it (after unlock) and clears it. */
    val openChat = MutableStateFlow<ToOpen?>(null)

    /** A run of an automation its notification asked to open; the shell opens it (after unlock) and clears it. */
    val openRun = MutableStateFlow<ToOpen?>(null)

    /** A launcher shortcut or the widget asked for this main screen (a key from [DeepLink.SCREENS]). */
    val openScreen = MutableStateFlow<String?>(null)

    /** A `notesmcp://connect` link waiting to fill in the Connect screen. */
    val connectLink = MutableStateFlow<DeepLink.Connect?>(null)

    /** The accounts on this phone; the open one is what the screens show. */
    val accounts = Accounts(this, context.getSharedPreferences("accounts", Context.MODE_PRIVATE), appScope)

    /** An account signed out while its server could not be reached, by name: its key works until it is revoked. */
    val keyLeftWorking = MutableStateFlow<String?>(null)

    fun start() {
        appScope.launch {
            accounts.start()
            accounts.all().forEach { it.awaitReady() }
            reminderScheduler.apply(settings.remindersEnabled.value)
            launch { redrawWidget() }
            // Only a key that sees agent chats checks them; signing out or a narrower key stops the check.
            launch { accounts.anyRunsAgents.collect(agentChatScheduler::apply) }
            // A key that runs agents always locks the app; a narrower key or signing out leaves the choice to you.
            launch { followLockRequirement(accounts.anyRunsAgents, settings::setLockRequired, appLock) }
        }
    }

    /** [account] signed out: it leaves the phone when there is another. */
    suspend fun leave(account: AccountContainer, was: Account?, keyStillWorks: Boolean) {
        // The only account shows this on its Connect screen instead.
        if (keyStillWorks && accounts.list.value.accounts.size > 1) {
            keyLeftWorking.value = AccountNames.of(accounts.saved(account.id)?.name, was)
        }
        accounts.remove(account.id)
    }

    /** The widget shows the open account: it redraws when that changes, its list changes or the app locks. */
    private suspend fun redrawWidget() {
        val rows = accounts.open.flatMapLatest { open ->
            open.awaitReady()
            open.sync.today.observe().map { today -> open.id to today.actNow.map { it.id to it.title } }
        }
        combine(rows, settings.appLocked()) { list, lock -> list to lock }
            .distinctUntilChanged()
            .collect { TodayWidget().updateAll(appContext) }
    }
}
