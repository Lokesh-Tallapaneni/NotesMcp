package app.notesmcp.android.data.outbox

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import app.notesmcp.android.NotesApp
import app.notesmcp.android.di.AccountFiles
import java.util.concurrent.TimeUnit

private const val KEY_ACCOUNT = "account"
private const val WORK_NAME = "outbox-run"
private const val RETRY_WORK_NAME = "outbox-retry"
private const val BACKOFF_MS = 30_000L

/**
 * Runs the outbox when a network is available. A run that could not finish schedules its own delayed retry under a
 * separate name, so a user's Retry or a reconnect is never queued behind a backoff timer.
 */
class OutboxWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        // Work queued before the app had several accounts names none: it is the first one's.
        val accountId = inputData.getString(KEY_ACCOUNT) ?: AccountFiles.FIRST
        // Signed out since: what it had to send went with it.
        val container = (applicationContext as NotesApp).container.accounts.find(accountId) ?: return Result.success()
        container.awaitReady()
        val outcome = container.outbox.processor.processAll()
        if (!outcome.finished && outcome.paused == null) {
            container.outbox.kick.retryAfter(outcome.retryAfterMs ?: BACKOFF_MS)
        }
        return Result.success()
    }
}

/** [OutboxKick] on WorkManager: one unique job; a kick while it runs appends a follow-up run, so nothing is missed. */
class WorkManagerOutboxKick(context: Context, private val accountId: String) : OutboxKick {
    private val manager = WorkManager.getInstance(context)

    // Named by account, so one account's send never replaces or waits for another's.
    private val workName = "$WORK_NAME:$accountId"
    private val retryName = "$RETRY_WORK_NAME:$accountId"

    override fun kick() {
        manager.enqueueUniqueWork(workName, ExistingWorkPolicy.APPEND_OR_REPLACE, request(0L))
    }

    fun retryAfter(delayMs: Long) {
        manager.enqueueUniqueWork(retryName, ExistingWorkPolicy.REPLACE, request(delayMs))
    }

    /** Nothing more is sent for this account. */
    fun cancel() {
        manager.cancelUniqueWork(workName)
        manager.cancelUniqueWork(retryName)
    }

    private fun request(delayMs: Long) = OneTimeWorkRequestBuilder<OutboxWorker>()
        .setInputData(workDataOf(KEY_ACCOUNT to accountId))
        .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
        .setInitialDelay(delayMs, TimeUnit.MILLISECONDS)
        .build()
}
