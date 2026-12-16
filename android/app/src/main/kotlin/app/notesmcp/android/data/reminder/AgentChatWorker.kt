package app.notesmcp.android.data.reminder

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import app.notesmcp.android.NotesApp
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.reminder.AgentChatNotices
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.sync.withLock

private const val WORK_NAME = "agent_chats"
private const val EVERY_MINUTES = 15L

/**
 * Every 15 minutes, with a connection: reads the chat list and announces answers you have not opened and messages
 * waiting for your approval. The server has no push, so this is as soon as Android lets the app look.
 */
class AgentChatWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val container = (applicationContext as NotesApp).container
        container.awaitReady()
        // Held from the account check to the last write, so a sign-out never lands in the middle.
        container.accountWork.withLock {
            if (container.sessionRepository.account.value?.canAdmin != true) return Result.success()
            val chats = container.agentSessions.chatList()
            if (chats.refresh() !is AppResult.Success) return Result.success()
            val list = chats.observe().first()?.value ?: return Result.success()
            val notices = AgentChatNotices.plan(list, container.clock.now(), container.settings.notified())
            if (notices.isNotEmpty() && container.agentChatNotifier.show(notices)) {
                container.settings.markNotified(notices.map { it.key })
            }
        }
        return Result.success()
    }
}

/** Runs the agent chat check while a key that sees agent chats is signed in. */
class AgentChatScheduler(context: Context) {
    private val manager = WorkManager.getInstance(context)

    fun apply(enabled: Boolean) {
        if (enabled) {
            val online = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()
            val request = PeriodicWorkRequestBuilder<AgentChatWorker>(EVERY_MINUTES, TimeUnit.MINUTES)
                .setConstraints(online)
                .build()
            manager.enqueueUniquePeriodicWork(WORK_NAME, ExistingPeriodicWorkPolicy.KEEP, request)
        } else {
            manager.cancelUniqueWork(WORK_NAME)
        }
    }
}
