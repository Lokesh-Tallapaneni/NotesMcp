package app.notesmcp.android.data.reminder

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkInfo
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import app.notesmcp.android.NotesApp
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.di.AccountContainer
import app.notesmcp.android.di.announce
import app.notesmcp.android.domain.reminder.AgentChatNotices
import app.notesmcp.android.domain.reminder.AgentRunNotices
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withTimeoutOrNull

private const val WORK_NAME = "agent_chats"
private const val EVERY_MINUTES = 15L
private const val SOON_NAME = "agent_chats_soon"
private const val SOON_SECONDS = 60L

/**
 * Every 15 minutes, with a connection, and every minute while an agent is answering: reads the chat list and
 * announces answers you have not opened, messages waiting for your approval, runs of automations waiting for your
 * Run or Skip, and tool calls waiting for your Allow or Deny (refused after 30 minutes unanswered). The server has no
 * push, so this is as soon as Android lets the app look; Doze can still stretch the minute.
 */
class AgentChatWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val phone = (applicationContext as NotesApp).container
        // Every account, whichever is open.
        val soon = phone.accounts.all().map { check(it) }.any { it }
        if (soon) phone.agentChatScheduler.soon()
        return Result.success()
    }

    /** True when an agent of [container] is still answering, so another look soon is worth it. */
    private suspend fun check(container: AccountContainer): Boolean {
        container.awaitReady()
        // Held from the account check to the last write, so a sign-out never lands in the middle.
        return container.accountWork.withLock {
            if (container.sessionRepository.account.value?.canAdmin != true) return false
            announceRuns(container)
            val chats = container.agentSessions.chatList()
            // Capped like the reminder check's refresh: the sign-out lock is held.
            if (withTimeoutOrNull(BACKGROUND_REFRESH_MS) {
                    chats.refresh()
                } !is AppResult.Success
            ) {
                return false
            }
            val list = chats.observe().first()?.value ?: return false
            val notices = AgentChatNotices.plan(list, container.clock.now(), container.settings.notified())
            if (notices.isNotEmpty() && container.announce { container.phone.agentChatNotifier.show(it, notices) }) {
                container.settings.markNotified(notices.map { it.key })
            }
            AgentChatNotices.checkSoon(list)
        }
    }
}

/** Says that runs of automations wait for you, and takes the notice off once none does. */
private suspend fun announceRuns(container: AccountContainer) {
    val runs = container.agentRuns.runs()
    val read = withTimeoutOrNull(BACKGROUND_REFRESH_MS) { runs.refresh() }
    val view = runs.observe().first()?.value?.takeIf { read is AppResult.Success } ?: return
    if (view.waiting == 0) {
        container.phone.agentRunNotifier.clear(container.id)
        return
    }
    val notice = AgentRunNotices.plan(view, container.settings.notified()) ?: return
    if (container.announce { container.phone.agentRunNotifier.show(it, notice) }) {
        container.settings.markNotified(notice.keys)
    }
}

/** Runs the agent chat check while a key that sees agent chats is signed in. */
class AgentChatScheduler(context: Context) {
    private val manager = WorkManager.getInstance(context)
    private val online = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()

    /**
     * One more check in about a minute. At most one waits at a time: a check that finds an agent still working asks
     * again, appended after itself, so the checks form one chain and never pile up.
     */
    suspend fun soon() {
        val waiting = manager.getWorkInfosForUniqueWorkFlow(SOON_NAME).first()
            .any { it.state == WorkInfo.State.ENQUEUED || it.state == WorkInfo.State.BLOCKED }
        if (waiting) return
        val request = OneTimeWorkRequestBuilder<AgentChatWorker>()
            .setInitialDelay(SOON_SECONDS, TimeUnit.SECONDS)
            .setConstraints(online)
            .build()
        manager.enqueueUniqueWork(SOON_NAME, ExistingWorkPolicy.APPEND_OR_REPLACE, request)
    }

    fun apply(enabled: Boolean) {
        if (enabled) {
            val request = PeriodicWorkRequestBuilder<AgentChatWorker>(EVERY_MINUTES, TimeUnit.MINUTES)
                .setConstraints(online)
                .build()
            manager.enqueueUniquePeriodicWork(WORK_NAME, ExistingPeriodicWorkPolicy.KEEP, request)
        } else {
            manager.cancelUniqueWork(WORK_NAME)
            manager.cancelUniqueWork(SOON_NAME)
        }
    }
}
