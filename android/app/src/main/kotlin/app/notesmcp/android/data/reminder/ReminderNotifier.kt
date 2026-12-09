package app.notesmcp.android.data.reminder

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import app.notesmcp.android.MainActivity
import app.notesmcp.android.R
import app.notesmcp.android.domain.link.DeepLink
import app.notesmcp.android.domain.reminder.Reminder
import app.notesmcp.android.domain.reminder.ReminderAction

private const val CHANNEL_ID = "reminders"
private const val REQUEST_SPREAD = 31

/** Shows the due-task notifications. Nothing leaves the phone: the text is the task title and "Due now". */
class ReminderNotifier(private val context: Context) {
    fun canShow(): Boolean = NotificationManagerCompat.from(context).areNotificationsEnabled()

    /** Returns false when notifications are switched off, so the reminders are kept for later. */
    fun show(reminders: List<Reminder>): Boolean {
        if (!canShow()) return false
        ensureChannel()
        val manager = NotificationManagerCompat.from(context)
        reminders.forEach { reminder ->
            val open = PendingIntent.getActivity(
                context,
                reminder.key.hashCode(),
                openIntent(context, reminder),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
            )
            manager.notify(reminder.key.hashCode(), reminderNotification(context, reminder, open))
        }
        return true
    }

    /** Takes every shown reminder off the screen (sign-out: they are the old server's tasks). */
    fun clearAll() {
        NotificationManagerCompat.from(context).cancelAll()
    }

    private fun ensureChannel() {
        val channel = NotificationChannel(
            CHANNEL_ID,
            context.getString(R.string.reminder_channel),
            NotificationManager.IMPORTANCE_DEFAULT
        )
        context.getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
    }
}

/** Opens the app on the reminder's task (through the app lock, if it is on), with the same link a user could tap. */
internal fun openIntent(context: Context, reminder: Reminder): Intent =
    Intent(Intent.ACTION_VIEW, Uri.parse(DeepLink.itemUri(reminder.itemId)), context, MainActivity::class.java)
        .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP)

private fun actionIntent(context: Context, reminder: Reminder, action: ReminderAction): PendingIntent {
    val intent = Intent(context, ReminderActionReceiver::class.java)
        .setAction("app.notesmcp.android.REMINDER_${action.wire.uppercase()}")
        .putExtra(EXTRA_ITEM_ID, reminder.itemId)
        .putExtra(EXTRA_ACTION, action.wire)
        .putExtra(EXTRA_NOTIFICATION_ID, reminder.key.hashCode())
    return PendingIntent.getBroadcast(
        context,
        reminder.key.hashCode() * REQUEST_SPREAD + action.ordinal,
        intent,
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
    )
}

private fun buttonFor(context: Context, reminder: Reminder, action: ReminderAction, label: Int) =
    NotificationCompat.Action.Builder(0, context.getString(label), actionIntent(context, reminder, action)).build()

/** On a secure lock screen the task's title is hidden: the public version says only that something is due. */
internal fun reminderNotification(context: Context, reminder: Reminder, open: PendingIntent): Notification {
    val dueNow = context.getString(R.string.reminder_due_now)
    val public = NotificationCompat.Builder(context, CHANNEL_ID)
        .setSmallIcon(R.drawable.ic_today)
        .setContentTitle(context.getString(R.string.reminder_public_title))
        .setContentText(dueNow)
        .build()
    return NotificationCompat.Builder(context, CHANNEL_ID)
        .setSmallIcon(R.drawable.ic_today)
        .setContentTitle(reminder.title)
        .setContentText(dueNow)
        .setContentIntent(open)
        .setAutoCancel(true)
        .setCategory(NotificationCompat.CATEGORY_REMINDER)
        .setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
        .setPublicVersion(public)
        .addAction(buttonFor(context, reminder, ReminderAction.COMPLETE, R.string.reminder_complete))
        .addAction(buttonFor(context, reminder, ReminderAction.SNOOZE, R.string.reminder_snooze))
        .build()
}
