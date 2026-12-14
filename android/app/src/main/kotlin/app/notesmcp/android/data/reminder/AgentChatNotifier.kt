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
import app.notesmcp.android.domain.reminder.ChatNotice

private const val CHANNEL_ID = "agent_chats"

/** Says when an agent answered you or its messages wait for your approval; one notification per chat. */
class AgentChatNotifier(private val context: Context) {
    /** Returns false when notifications are switched off, so the notices are kept for later. */
    fun show(notices: List<ChatNotice>): Boolean {
        val manager = NotificationManagerCompat.from(context)
        if (!manager.areNotificationsEnabled()) return false
        ensureChannel()
        notices.forEach { notice ->
            val link = Uri.parse(DeepLink.chatUri(notice.chatId))
            val intent = Intent(Intent.ACTION_VIEW, link, context, MainActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP)
            val flags = PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
            val open = PendingIntent.getActivity(context, notice.chatId.hashCode(), intent, flags)
            // Keyed by chat: a newer answer in the same chat replaces the older notification.
            manager.notify(CHANNEL_ID, notice.chatId.hashCode(), chatNotification(context, notice, open))
        }
        return true
    }

    private fun ensureChannel() {
        val channel = NotificationChannel(
            CHANNEL_ID,
            context.getString(R.string.agents_notice_channel),
            NotificationManager.IMPORTANCE_DEFAULT
        )
        context.getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
    }
}

/** On a secure lock screen what an agent wrote is hidden: the public version names only the kind of notice. */
internal fun chatNotification(context: Context, notice: ChatNotice, open: PendingIntent): Notification {
    val text = noticeText(context, notice)
    val public = NotificationCompat.Builder(context, CHANNEL_ID)
        .setSmallIcon(R.drawable.ic_agents)
        .setContentTitle(context.getString(R.string.agents_notice_public))
        .build()
    return NotificationCompat.Builder(context, CHANNEL_ID)
        .setSmallIcon(R.drawable.ic_agents)
        .setContentTitle(notice.title)
        .setContentText(text)
        .setStyle(NotificationCompat.BigTextStyle().bigText(text))
        .setContentIntent(open)
        .setAutoCancel(true)
        .setCategory(NotificationCompat.CATEGORY_MESSAGE)
        .setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
        .setPublicVersion(public)
        .build()
}

internal fun noticeText(context: Context, notice: ChatNotice): String = when {
    notice.waiting > 0 ->
        context.resources.getQuantityString(R.plurals.agents_notice_waiting, notice.waiting, notice.waiting)
    notice.author != null && notice.preview != null ->
        context.getString(R.string.agents_notice_answer, notice.author, notice.preview)
    else -> notice.preview ?: context.getString(R.string.agents_notice_public)
}
