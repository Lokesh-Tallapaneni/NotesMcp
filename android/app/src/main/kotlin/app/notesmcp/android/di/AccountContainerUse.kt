package app.notesmcp.android.di

import app.notesmcp.android.data.reminder.NoticeFrom
import app.notesmcp.android.domain.time.ServerDay
import app.notesmcp.android.ui.feature.item.ClockContext

/**
 * Shows notifications of this account, naming it when the phone has several. True when they need no showing again:
 * shown, or the account is muted, so turning its notifications back on brings no pile of old ones.
 */
fun AccountContainer.announce(show: (NoticeFrom) -> Boolean): Boolean {
    val accounts = phone.accounts
    if (accounts.saved(id)?.muted == true) return true
    return show(NoticeFrom(id, accounts.nameWhenSeveral(id)))
}

/** Now, and the server's zone, for the snooze and due-date choices and the quick-add line. */
fun AccountContainer.serverClock() =
    ClockContext(clock.now(), ServerDay.zoneOf(sessionRepository.account.value?.serverTimezone))

/** Whether its key runs agents; false until the key store is open, which reading earlier would wait for. */
val AccountContainer.isReadyAdmin: Boolean
    get() = ready.value && sessionRepository.account.value?.canAdmin == true
