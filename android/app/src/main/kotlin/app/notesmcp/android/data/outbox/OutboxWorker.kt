package app.notesmcp.android.data.outbox

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import app.notesmcp.android.NotesApp
import java.util.concurrent.TimeUnit

private const val WORK_NAME = "outbox-run"
private const val RETRY_WORK_NAME = "outbox-retry"
private const val BACKOFF_MS = 30_000L

/**
 * Runs the outbox when a network is available. A run that could not finish schedules its own delayed retry under a
 * separate name, so a user's Retry or a reconnect is never queued behind a backoff timer.
 */
class OutboxWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val container = (applicationContext as NotesApp).container
        container.awaitReady()
        val outcome = container.outbox.processor.processAll()
        if (!outcome.finished && outcome.paused == null) {
            WorkManagerOutboxKick(applicationContext).retryAfter(outcome.retryAfterMs ?: BACKOFF_MS)
        }
        return Result.success()
    }
}

/** [OutboxKick] on WorkManager: one unique job; a kick while it runs appends a follow-up run, so nothing is missed. */
class WorkManagerOutboxKick(context: Context) : OutboxKick {
    private val manager = WorkManager.getInstance(context)

    override fun kick() {
        manager.enqueueUniqueWork(WORK_NAME, ExistingWorkPolicy.APPEND_OR_REPLACE, request(0L))
    }

    fun retryAfter(delayMs: Long) {
        manager.enqueueUniqueWork(RETRY_WORK_NAME, ExistingWorkPolicy.REPLACE, request(delayMs))
    }

    private fun request(delayMs: Long) = OneTimeWorkRequestBuilder<OutboxWorker>()
        .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
        .setInitialDelay(delayMs, TimeUnit.MILLISECONDS)
        .build()
}
