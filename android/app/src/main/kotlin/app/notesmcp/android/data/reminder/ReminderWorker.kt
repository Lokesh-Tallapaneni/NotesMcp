package app.notesmcp.android.data.reminder

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import app.notesmcp.android.NotesApp
import app.notesmcp.android.domain.reminder.ReminderPlanner
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.sync.withLock

private const val WORK_NAME = "reminders"
private const val EVERY_MINUTES = 15L

/** Every 15 minutes: announce tasks that are about to be due, from what was last synced. */
class ReminderWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val container = (applicationContext as NotesApp).container
        container.awaitReady()
        if (!container.settings.remindersEnabled.value) return Result.success()
        // Held from the account check to the last write, so a sign-out never lands in the middle.
        container.accountWork.withLock {
            if (container.sessionRepository.account.value == null) return Result.success()
            // A fresher list is nice to have, not required: with no connection the saved one is used.
            container.sync.tasks.refresh()
            val tasks = container.sync.tasks.observe().first()
            val due = ReminderPlanner.plan(tasks, container.clock.now(), container.settings.notified())
            if (due.isNotEmpty() && container.reminderNotifier.show(due)) {
                container.settings.markNotified(due.map { it.key })
            }
        }
        return Result.success()
    }
}

/** Turns the periodic reminder job on or off. */
class ReminderScheduler(context: Context) {
    private val manager = WorkManager.getInstance(context)

    fun apply(enabled: Boolean) {
        if (enabled) {
            val request = PeriodicWorkRequestBuilder<ReminderWorker>(EVERY_MINUTES, TimeUnit.MINUTES).build()
            manager.enqueueUniquePeriodicWork(WORK_NAME, ExistingPeriodicWorkPolicy.UPDATE, request)
        } else {
            manager.cancelUniqueWork(WORK_NAME)
        }
    }
}
