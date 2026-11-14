package app.notesmcp.android.data.outbox

import android.content.Context
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import app.notesmcp.android.NotesApp
import java.util.concurrent.TimeUnit

private const val WORK_NAME = "outbox"
private const val BACKOFF_SECONDS = 30L

/** Runs the outbox when a network is available; the system retries with backoff when a run asks for it. */
class OutboxWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val container = (applicationContext as NotesApp).container
        container.awaitReady()
        val outcome = container.outboxProcessor.processAll()
        return if (outcome.finished || outcome.paused != null) Result.success() else Result.retry()
    }
}

/** [OutboxKick] on WorkManager: one unique job; a kick while it runs appends a follow-up run, so nothing is missed. */
class WorkManagerOutboxKick(context: Context) : OutboxKick {
    private val manager = WorkManager.getInstance(context)

    override fun kick() {
        val request = OneTimeWorkRequestBuilder<OutboxWorker>()
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, BACKOFF_SECONDS, TimeUnit.SECONDS)
            .build()
        manager.enqueueUniqueWork(WORK_NAME, ExistingWorkPolicy.APPEND_OR_REPLACE, request)
    }
}
