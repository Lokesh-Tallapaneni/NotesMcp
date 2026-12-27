package app.notesmcp.android.data.reminder

import android.app.KeyguardManager
import android.app.Notification
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import app.notesmcp.android.MainActivity
import app.notesmcp.android.R
import app.notesmcp.android.domain.link.DeepLink
import app.notesmcp.android.domain.reminder.ChatAlert

internal const val AGENT_CHANNEL_ID = "agent_chats"
internal const val CHATS = "chats"

/** Says when an agent answered you or its messages wait for your approval; one notification per chat. */
class AgentChatNotifier(private val context: Context) {
    /** Returns false when the app's notifications or this channel are switched off, so the notices are kept. */
    fun show(from: NoticeFrom, notices: List<ChatAlert>): Boolean {
        if (!openChannel(context, AGENT_CHANNEL_ID, context.getString(R.string.agents_notice_channel))) return false
        val manager = NotificationManagerCompat.from(context)
        notices.forEach { notice ->
            val open = opening(context, from, DeepLink.chatUri(notice.chatId))
            // Keyed by chat: a newer answer in the same chat replaces the older notification.
            val answers = if (canAnswerFromShade(context)) askAnswers(context, from, notice) else emptyList()
            val shown = chatNotification(context, from, notice, open, answers)
            manager.notify(from.tag(CHATS), notice.chatId.hashCode(), shown)
        }
        return true
    }
}

/** A tap opens the app at [link] of the account the notice is [from]. */
internal fun opening(context: Context, from: NoticeFrom, link: String): PendingIntent {
    val intent = Intent(Intent.ACTION_VIEW, Uri.parse(link), context, MainActivity::class.java)
        .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP)
        .from(from)
    val flags = PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
    return PendingIntent.getActivity(context, from.tag(link).hashCode(), intent, flags)
}

/** On a secure lock screen what an agent wrote is hidden: the public version names only the kind of notice. */
internal fun chatNotification(
    context: Context,
    from: NoticeFrom,
    notice: ChatAlert,
    open: PendingIntent,
    answers: List<NotificationCompat.Action> = emptyList()
): Notification {
    val builder = agentNotification(context, from, notice.title, noticeText(context, notice), open)
    answers.forEach(builder::addAction)
    return builder.build()
}

/** A notification about agents: what it says is hidden on a locked screen, where only its kind shows. */
internal fun agentNotification(
    context: Context,
    from: NoticeFrom,
    title: String,
    text: String,
    open: PendingIntent
): NotificationCompat.Builder {
    val public = NotificationCompat.Builder(context, AGENT_CHANNEL_ID)
        .setSmallIcon(R.drawable.ic_agents)
        .setContentTitle(context.getString(R.string.agents_notice_public))
        .build()
    return NotificationCompat.Builder(context, AGENT_CHANNEL_ID)
        .setSmallIcon(R.drawable.ic_agents)
        .setContentTitle(title)
        .setContentText(text)
        .setSubText(from.name)
        .setStyle(NotificationCompat.BigTextStyle().bigText(text))
        .setContentIntent(open)
        .setAutoCancel(true)
        .setCategory(NotificationCompat.CATEGORY_MESSAGE)
        .setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
        .setPublicVersion(public)
}

/**
 * An ask is answered from the shade only where Android makes the tap unlock the phone first (12 and later, with a
 * screen lock), since a key that runs agents always locks the app. Elsewhere the notification opens the chat.
 */
private fun canAnswerFromShade(context: Context): Boolean = Build.VERSION.SDK_INT >= Build.VERSION_CODES.S &&
    context.getSystemService(KeyguardManager::class.java)?.isDeviceSecure == true

/** Deny and Allow for a waiting tool call; none for any other notice. */
internal fun askAnswers(context: Context, from: NoticeFrom, notice: ChatAlert): List<NotificationCompat.Action> {
    val askId = notice.askId ?: return emptyList()
    return listOf(false to R.string.agents_chat_deny, true to R.string.agents_chat_allow).map { (allow, label) ->
        val intent = Intent(context, AgentAskReceiver::class.java)
            .from(from)
            .putExtra(EXTRA_CHAT_ID, notice.chatId)
            .putExtra(EXTRA_ASK_ID, askId)
            .putExtra(EXTRA_ALLOW, allow)
        val flags = PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        val request = (from.tag(notice.chatId) + askId + allow).hashCode()
        NotificationCompat.Action.Builder(
            0,
            context.getString(label),
            PendingIntent.getBroadcast(context, request, intent, flags)
        )
            .setAuthenticationRequired(true)
            .build()
    }
}

internal fun noticeText(context: Context, notice: ChatAlert): String = when {
    notice.asking -> context.getString(R.string.agents_notice_ask, notice.author.orEmpty(), notice.preview.orEmpty())
    notice.waiting > 0 ->
        context.resources.getQuantityString(R.plurals.agents_notice_waiting, notice.waiting, notice.waiting)
    notice.author != null && notice.preview != null ->
        context.getString(R.string.agents_notice_answer, notice.author, notice.preview)
    else -> notice.preview ?: context.getString(R.string.agents_notice_public)
}
