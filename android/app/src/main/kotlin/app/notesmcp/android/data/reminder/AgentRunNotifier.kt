package app.notesmcp.android.data.reminder

import android.app.NotificationManager
import android.content.Context
import androidx.core.app.NotificationManagerCompat
import app.notesmcp.android.R
import app.notesmcp.android.domain.link.DeepLink
import app.notesmcp.android.domain.reminder.RunNotice

private const val RUNS = "runs"

/** Says that runs of automations wait for you; one notification per account, replaced as their number changes. */
class AgentRunNotifier(private val context: Context) {
    /**
     * Returns false when the app's notifications or this channel are switched off, so the notice is kept. With
     * nothing new to say it only corrects a notice still showing, silently: one you swiped away stays away.
     */
    fun show(from: NoticeFrom, notice: RunNotice): Boolean {
        if (!notice.fresh && !isShown(from)) return true
        if (!openChannel(context, AGENT_CHANNEL_ID, context.getString(R.string.agents_notice_channel))) return false
        val open = opening(context, from, DeepLink.runUri(notice.runId))
        val shown = agentNotification(context, from, runNoticeTitle(context, notice), notice.title, open)
            .setOnlyAlertOnce(!notice.fresh)
            .build()
        NotificationManagerCompat.from(context).notify(from.tag(RUNS), RUNS.hashCode(), shown)
        return true
    }

    private fun isShown(from: NoticeFrom): Boolean =
        context.getSystemService(NotificationManager::class.java).activeNotifications.any { it.tag == from.tag(RUNS) }

    /** Nothing waits any more: it was answered here or on the web, or ran out of time. */
    fun clear(accountId: String) =
        NotificationManagerCompat.from(context).cancel(NoticeFrom(accountId).tag(RUNS), RUNS.hashCode())
}

/** "Triage waits for you" over the item's title, or "3 runs wait for you" over the oldest one's. */
internal fun runNoticeTitle(context: Context, notice: RunNotice): String = if (notice.waiting == 1) {
    context.getString(R.string.agents_notice_run, notice.automation)
} else {
    context.resources.getQuantityString(R.plurals.automation_waiting, notice.waiting, notice.waiting)
}
