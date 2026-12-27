package app.notesmcp.android.data.reminder

import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationManagerCompat
import app.notesmcp.android.di.AccountFiles

/** The account a notification is about: its buttons and its tap act on that one, whichever is open. */
internal const val EXTRA_ACCOUNT = "account"

/** Which account a notification comes from; [name] is null when the phone has only one, which needs no telling. */
data class NoticeFrom(val accountId: String, val name: String? = null) {
    /** Two accounts' notifications never replace each other, and one account's can be taken off together. */
    internal fun tag(kind: String): String = "$accountId/$kind"
}

internal fun Intent.from(account: NoticeFrom): Intent = putExtra(EXTRA_ACCOUNT, account.accountId)

/** The account an intent names; one made before the phone could hold several names none, and means the first. */
internal fun Intent.accountId(): String = getStringExtra(EXTRA_ACCOUNT) ?: AccountFiles.FIRST

/** Takes one account's notifications off the screen (sign-out: they are its server's tasks and chats). */
internal fun clearNotices(context: Context, accountId: String) {
    val manager = NotificationManagerCompat.from(context)
    val prefix = NoticeFrom(accountId).tag("")
    manager.activeNotifications.filter { it.tag?.startsWith(prefix) == true }.forEach { manager.cancel(it.tag, it.id) }
}
