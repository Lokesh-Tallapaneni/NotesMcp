package app.notesmcp.android.data.reminder

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationManagerCompat
import app.notesmcp.android.NotesApp
import app.notesmcp.android.core.result.errorOrNull
import app.notesmcp.android.core.result.meansStaleCopy
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch

internal const val EXTRA_CHAT_ID = "chat_id"
internal const val EXTRA_ASK_ID = "ask_id"
internal const val EXTRA_ALLOW = "allow"

/**
 * Allow or Deny from an agent's ask notification, without opening the app. The notification goes once the answer is
 * taken, or when the ask no longer waits (answered elsewhere or refused after 30 minutes); it stays on any other
 * failure, such as no connection, so the person can still open the chat and answer there.
 */
class AgentAskReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val chatId = intent.getStringExtra(EXTRA_CHAT_ID) ?: return
        val askId = intent.getStringExtra(EXTRA_ASK_ID) ?: return
        val allow = intent.getBooleanExtra(EXTRA_ALLOW, false)
        val pending = goAsync()
        val from = NoticeFrom(intent.accountId())
        val container = (context.applicationContext as NotesApp).container.accounts.find(from.accountId)
        CoroutineScope(Dispatchers.IO).launch {
            try {
                // Signed out meanwhile: there is nobody to answer for, so the notification only goes.
                val error = container?.let {
                    it.awaitReady()
                    it.agentSessions.answerAsk(chatId, askId, allow).errorOrNull()
                }
                if (error == null || error.meansStaleCopy) {
                    NotificationManagerCompat.from(context).cancel(from.tag(CHATS), chatId.hashCode())
                }
            } finally {
                pending.finish()
            }
        }
    }
}
