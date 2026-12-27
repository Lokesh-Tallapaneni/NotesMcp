package app.notesmcp.android.data.reminder

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationManagerCompat
import app.notesmcp.android.NotesApp
import app.notesmcp.android.core.result.errorOrNull
import app.notesmcp.android.domain.reminder.ReminderAction
import app.notesmcp.android.domain.time.ServerDay
import java.time.Instant
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch

internal const val EXTRA_ITEM_ID = "item_id"
internal const val EXTRA_ACTION = "reminder_action"
internal const val EXTRA_NOTIFICATION_ID = "notification_id"

/**
 * Runs Complete or Snooze from a reminder notification without opening the app. The change goes through the same
 * editor as the app (so offline it waits in the outbox); the notification is dismissed when it was accepted or
 * queued, and stays when it was refused, so nothing is lost silently.
 */
class ReminderActionReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val action = ReminderAction.parse(intent.getStringExtra(EXTRA_ACTION)) ?: return
        val itemId = intent.getStringExtra(EXTRA_ITEM_ID) ?: return
        val notificationId = intent.getIntExtra(EXTRA_NOTIFICATION_ID, 0)
        val pending = goAsync()
        val from = NoticeFrom(intent.accountId())
        val container = (context.applicationContext as NotesApp).container.accounts.find(from.accountId)
        CoroutineScope(Dispatchers.IO).launch {
            try {
                // The database and outbox are ready (a cold start opens them here) before anything is written.
                container?.awaitReady()
                // The same zone the app's Today uses, so "Tomorrow" from the notification is the app's tomorrow.
                val zone = ServerDay.zoneOf(container?.sessionRepository?.account?.value?.serverTimezone)
                // Queued, not sent here: a broadcast has about 10 s, an online request can take longer, and the
                // outbox's background send survives this process ending.
                val result = container?.editing?.items?.performLater(itemId, action.toItemAction(Instant.now(), zone))
                // Null when the account was signed out meanwhile: there is nothing left to change.
                if (result?.errorOrNull() == null) {
                    NotificationManagerCompat.from(context).cancel(from.tag(REMINDERS), notificationId)
                }
            } finally {
                pending.finish()
            }
        }
    }
}
