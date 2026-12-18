package app.notesmcp.android.data.outbox

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.local.ItemDao
import app.notesmcp.android.data.local.OutboxDao
import app.notesmcp.android.data.local.OutboxEntity
import app.notesmcp.android.data.local.OutboxState
import app.notesmcp.android.data.local.OutboxType
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.data.remote.dto.AgentChatPostRequestDto
import app.notesmcp.android.data.remote.dto.ClearableField
import app.notesmcp.android.data.remote.dto.CreateItemRequestDto
import app.notesmcp.android.data.remote.dto.ItemPatchDto
import app.notesmcp.android.domain.outbox.ChangeKind
import app.notesmcp.android.domain.outbox.Problem
import app.notesmcp.android.domain.outbox.WaitReason
import java.time.Duration
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json

/** How a processing run ended. */
data class ProcessOutcome(
    /** Nothing is left to send right now. */
    val finished: Boolean,
    /** When to try again, if something is waiting on the network or a rate limit. */
    val retryAfterMs: Long? = null,
    /** The whole queue is paused until the user acts (new key, server update). */
    val paused: Pause? = null
) {
    enum class Pause { UNAUTHORIZED, SERVER_TOO_OLD }
}

private val STALE_AFTER: Duration = Duration.ofHours(20)

/** Gateway, unavailable and timeout answers: the same request can succeed later. Other 5xx fail the same way again. */
private val TRANSIENT_SERVER_STATUS = setOf(502, 503, 504)
private const val BASE_BACKOFF_MS = 30_000L
private const val MAX_BACKOFF_MS = 900_000L
private const val MAX_SHIFT = 5
private const val MILLIS = 1000L

/** What one step decided for the rest of the run. */
internal sealed interface Step {
    data object Continue : Step

    data class Stop(val retryAfterMs: Long) : Step

    data class Pause(val reason: ProcessOutcome.Pause) : Step
}

/**
 * Sends the outbox in order (spec 7.5). Rules this class keeps: the create is sent only if no answer to it was ever
 * received; its server id is stored before anything else is sent; only follow-ups not yet done are sent; an action
 * that was sent once and is older than the safe window is never sent again without the user.
 */
class OutboxProcessor(
    private val api: NotesApi,
    private val outbox: OutboxDao,
    private val items: ItemDao,
    private val clock: AppClock,
    private val json: Json,
    private val onUnauthorized: () -> Unit,
    private val afterItemSent: suspend () -> Unit,
    private val staleAfter: () -> Duration = { STALE_AFTER }
) {
    private val runLock = Mutex()

    /** One run at a time: a user's Retry and a scheduled retry can both ask for a run. */
    suspend fun processAll(): ProcessOutcome = runLock.withLock { processInOrder() }

    private suspend fun processInOrder(): ProcessOutcome {
        outbox.resetSending()
        var earliestRetry: Long? = null
        for (queued in outbox.pendingInOrder()) {
            val current = outbox.get(queued.id)
            // Strict order: an earlier action waiting to retry holds every later one back.
            if (current != null && current.state == OutboxState.PENDING.name && notYetDue(current)) {
                return ProcessOutcome(false, retryAfterMs = earliest(earliestRetry, current.nextAttemptAt!! - now()))
            }
            if (current == null || !isReady(current)) {
                earliestRetry = earliest(earliestRetry, current?.nextAttemptAt?.let { it - now() })
                continue
            }
            val step = send(current)
            if (step is Step.Stop) return ProcessOutcome(false, retryAfterMs = step.retryAfterMs)
            if (step is Step.Pause) return ProcessOutcome(false, paused = step.reason)
        }
        return ProcessOutcome(finished = earliestRetry == null, retryAfterMs = earliestRetry)
    }

    /** Ready: still waiting, its retry time has come, and no queued project holds it back. */
    private suspend fun isReady(row: OutboxEntity): Boolean =
        row.state == OutboxState.PENDING.name && !notYetDue(row) && !waitsForProject(row)

    private fun now() = clock.now().toEpochMilli()

    private fun notYetDue(row: OutboxEntity) = (row.nextAttemptAt ?: 0L) > now()

    private fun earliest(a: Long?, b: Long?): Long? = listOfNotNull(a, b).minOrNull()?.coerceAtLeast(0L)

    /** A task queued under a queued project waits until that project has its real id. */
    private suspend fun waitsForProject(row: OutboxEntity): Boolean {
        if (row.type != OutboxType.CREATE_ITEM.name) return false
        val ref = json.decodeFromString(ItemPayload.serializer(), row.payload).projectRef
        return isLocalRef(ref) && outbox.byLocalRef(ref!!)?.serverId == null
    }

    private suspend fun send(row: OutboxEntity): Step {
        // A change to an existing item is safe to send again: complete, snooze and due set a state.
        val sentLongAgo = row.type != OutboxType.ITEM_ACTION.name &&
            row.firstSentAt != null &&
            row.serverId == null &&
            Duration.ofMillis(now() - row.firstSentAt) > staleAfter()
        if (sentLongAgo) return needsAttention(row, Problem.MaybeExists)
        return when (OutboxType.valueOf(row.type)) {
            OutboxType.CREATE_ITEM -> sendItem(row)
            OutboxType.CREATE_PROJECT -> sendProject(row)
            OutboxType.CREATE_TAG -> sendTag(row)
            OutboxType.ITEM_ACTION -> sendChange(row)
            OutboxType.AGENT_POST -> sendAgentPost(row)
        }
    }

    private suspend fun sendAgentPost(start: OutboxEntity): Step {
        val post = json.decodeFromString(AgentPostPayload.serializer(), start.payload)
        val sending = start.copy(
            state = OutboxState.SENDING.name,
            firstSentAt = start.firstSentAt ?: now(),
            attempts = start.attempts + 1
        )
        outbox.update(sending)
        val request =
            AgentChatPostRequestDto(post.body, post.replyTo, start.idempotencyKey, post.mentions.ifEmpty { null })
        return when (val result = api.agents.post(post.chatId, request)) {
            is AppResult.Failure -> failed(sending, result.error)
            is AppResult.Success -> {
                outbox.update(sending.copy(state = OutboxState.DONE.name, serverId = result.value.id, lastError = null))
                Step.Continue
            }
        }
    }

    private suspend fun sendChange(start: OutboxEntity): Step {
        val change = json.decodeFromString(ItemChangePayload.serializer(), start.payload)
        val sending = start.copy(
            state = OutboxState.SENDING.name,
            firstSentAt = start.firstSentAt ?: now(),
            attempts = start.attempts + 1
        )
        outbox.update(sending)
        val result: AppResult<Unit> = when (ChangeKind.valueOf(change.kind)) {
            ChangeKind.COMPLETE -> api.markDone(change.itemId, change.force)
            ChangeKind.REOPEN -> api.reopen(change.itemId)
            ChangeKind.SNOOZE -> api.snooze(change.itemId, change.value.orEmpty())
            ChangeKind.UNSNOOZE -> api.unsnooze(change.itemId)
            ChangeKind.SET_DUE -> api.editItem(change.itemId, ItemPatchDto(due = change.value))
            ChangeKind.CLEAR_DUE -> api.editItem(change.itemId, ItemPatchDto(clear = setOf(ClearableField.DUE)))
        }
        return when (result) {
            is AppResult.Failure -> failed(sending, result.error)
            is AppResult.Success -> {
                outbox.update(sending.copy(state = OutboxState.DONE.name, lastError = null))
                afterItemSent()
                Step.Continue
            }
        }
    }

    private suspend fun sendItem(start: OutboxEntity): Step {
        var row = start
        if (row.serverId == null) {
            when (val created = createItem(row)) {
                is Created.Stopped -> return created.step
                is Created.Stored -> row = created.row
            }
        }
        val followUps = json.decodeFromString(ListSerializer(FollowUp.serializer()), row.followUps)
        for ((index, followUp) in followUps.withIndex()) {
            if (followUp.done) continue
            val result = sendFollowUp(row.serverId!!, followUp)
            if (result is AppResult.Failure) return failed(row, result.error)
            val updated = followUps.toMutableList().also { it[index] = followUp.copy(done = true) }
            row = row.copy(followUps = json.encodeToString(ListSerializer(FollowUp.serializer()), updated))
            outbox.update(row)
        }
        outbox.update(row.copy(state = OutboxState.DONE.name, lastError = null))
        items.discardPending(row.localRef)
        afterItemSent()
        return Step.Continue
    }

    private sealed interface Created {
        data class Stored(val row: OutboxEntity) : Created

        data class Stopped(val step: Step) : Created
    }

    /** Sends the create. The row comes back with its server id stored, or the step to stop at when it failed. */
    private suspend fun createItem(start: OutboxEntity): Created {
        val payload = json.decodeFromString(ItemPayload.serializer(), start.payload)
        val projectId = resolveProject(payload.projectRef)
        val sending = start.copy(
            state = OutboxState.SENDING.name,
            firstSentAt = start.firstSentAt ?: now(),
            attempts = start.attempts + 1
        )
        outbox.update(sending)
        val request =
            CreateItemRequestDto(
                payload.title,
                payload.body,
                projectId,
                payload.tags,
                payload.isTask,
                start.idempotencyKey,
                due = payload.due,
                priority = payload.priority,
                repeat = payload.repeat
            )
        return when (val result = api.createItem(request)) {
            is AppResult.Failure -> Created.Stopped(failed(sending, result.error, createStep = true))
            is AppResult.Success -> {
                val stored = sending.copy(
                    serverId = result.value.id,
                    state = OutboxState.PENDING.name,
                    lastError = null
                )
                outbox.update(stored)
                Created.Stored(stored)
            }
        }
    }

    private suspend fun resolveProject(ref: String?): String? =
        if (isLocalRef(ref)) outbox.byLocalRef(ref!!)?.serverId else ref

    private suspend fun sendFollowUp(itemId: String, followUp: FollowUp): AppResult<Unit> = when (followUp.kind) {
        FollowUp.DUE -> when (val r = api.setDue(itemId, followUp.value)) {
            is AppResult.Failure -> r
            is AppResult.Success -> AppResult.Success(Unit)
        }
        FollowUp.REPEAT -> api.setRepeat(itemId, followUp.value)
        else -> api.setPriority(itemId, followUp.value)
    }

    private suspend fun sendProject(start: OutboxEntity): Step {
        val name = json.decodeFromString(NamePayload.serializer(), start.payload).name
        val existing = if (start.firstSentAt != null) findProjectByName(name) else null
        if (existing != null) return projectDone(start, existing)
        val sending = start.copy(
            state = OutboxState.SENDING.name,
            firstSentAt = start.firstSentAt ?: now(),
            attempts = start.attempts + 1
        )
        outbox.update(sending)
        return when (val result = api.createProject(name, start.idempotencyKey)) {
            is AppResult.Failure -> failed(sending, result.error)
            is AppResult.Success -> projectDone(sending, result.value.id)
        }
    }

    /** Older servers do not deduplicate projects, so one that was sent before is looked up by exact name first. */
    private suspend fun findProjectByName(name: String): String? =
        (api.projects() as? AppResult.Success)?.value?.projects?.firstOrNull { it.name == name && !it.archived }?.id

    /** Stores the real id and swaps it into every queued action that pointed at the temporary one, together. */
    private suspend fun projectDone(row: OutboxEntity, serverId: String): Step {
        outbox.update(row.copy(state = OutboxState.DONE.name, serverId = serverId, lastError = null))
        outbox.payloadsLike("%${row.localRef}%")
            .filter { it.id != row.id && it.type == OutboxType.CREATE_ITEM.name }
            .forEach { remapProject(it, row.localRef, serverId) }
        return Step.Continue
    }

    private suspend fun remapProject(dependent: OutboxEntity, localRef: String, serverId: String) {
        val payload = json.decodeFromString(ItemPayload.serializer(), dependent.payload)
        if (payload.projectRef != localRef) return
        val remapped = payload.copy(projectRef = serverId)
        outbox.update(dependent.copy(payload = json.encodeToString(ItemPayload.serializer(), remapped)))
    }

    private suspend fun sendTag(start: OutboxEntity): Step {
        val name = json.decodeFromString(NamePayload.serializer(), start.payload).name
        val sending = start.copy(
            state = OutboxState.SENDING.name,
            firstSentAt = start.firstSentAt ?: now(),
            attempts = start.attempts + 1
        )
        outbox.update(sending)
        return when (val result = api.createTag(name)) {
            is AppResult.Failure -> failed(sending, result.error)
            is AppResult.Success -> {
                outbox.update(sending.copy(state = OutboxState.DONE.name, lastError = null))
                Step.Continue
            }
        }
    }

    private suspend fun failed(row: OutboxEntity, error: AppError, createStep: Boolean = false): Step = when (error) {
        AppError.Unauthorized -> {
            outbox.update(row.copy(state = OutboxState.PENDING.name))
            onUnauthorized()
            Step.Pause(ProcessOutcome.Pause.UNAUTHORIZED)
        }
        AppError.RouteMissing -> {
            outbox.update(row.copy(state = OutboxState.PENDING.name))
            Step.Pause(ProcessOutcome.Pause.SERVER_TOO_OLD)
        }
        is AppError.RateLimited ->
            retryLater(row, error.retryAfterSeconds * MILLIS, WaitReason.SERVER_BUSY, countAttempt = false)
        else -> problemFor(error, createStep)?.let { needsAttention(row, it) }
            ?: retryLater(row, backoffFor(row.attempts), waitReasonFor(error), countAttempt = true)
    }

    private suspend fun retryLater(row: OutboxEntity, delayMs: Long, reason: WaitReason, countAttempt: Boolean): Step {
        outbox.update(
            row.copy(
                state = OutboxState.PENDING.name,
                nextAttemptAt = now() + delayMs,
                attempts = if (countAttempt) row.attempts else maxOf(0, row.attempts - 1),
                lastError = reason.encode()
            )
        )
        return Step.Stop(delayMs)
    }

    private suspend fun needsAttention(row: OutboxEntity, problem: Problem): Step {
        outbox.update(row.copy(state = OutboxState.NEEDS_ATTENTION.name, lastError = Problem.encode(problem)))
        return Step.Continue
    }

    private fun backoffFor(attempts: Int): Long =
        minOf(BASE_BACKOFF_MS shl minOf(attempts, MAX_SHIFT), MAX_BACKOFF_MS)
}

/**
 * Why [error] stops an action until the user acts, or null when sending it again later can succeed: no connection,
 * a slow or busy server, a gateway that is down. A retryable failure holds the actions after it back (the queue keeps
 * its order), so every other answer stops the action instead and the rest are still sent; one doomed change can never
 * hold the queue. The `when` names every error, so a new one has to choose.
 */
internal fun problemFor(error: AppError, createStep: Boolean): Problem? = when (error) {
    AppError.Offline, AppError.ServerNotAnswering, is AppError.RateLimited -> null
    // Handled before this, by pausing the whole queue.
    AppError.Unauthorized, AppError.RouteMissing -> null
    is AppError.ServerTrouble ->
        Problem.ServerFailed(error.status).takeUnless { error.status in TRANSIENT_SERVER_STATUS }
    is AppError.Forbidden -> Problem.Scope(error.neededScope)
    is AppError.Refused -> Problem.Refused(error.message)
    AppError.NotFound -> if (createStep) Problem.ProjectGone else Problem.NotFound
    is AppError.Conflict -> Problem.Conflict(error.message)
    is AppError.Validation -> Problem.Invalid(error.field, error.reason)
    is AppError.RecordRejected -> Problem.Invalid(
        error.errors.firstOrNull()?.path,
        error.errors.firstOrNull()?.rule.orEmpty()
    )
    AppError.ReadOnlyItem -> Problem.ReadOnly
    is AppError.Blocked -> Problem.Blocked(error.blockerCount)
    AppError.Cycle -> Problem.Unexpected("cycle_detected")
    AppError.AlreadyReviewed -> Problem.Unexpected("already_reviewed")
    is AppError.SyncFailed -> Problem.Unexpected(error.reason ?: error.outcome)
    is AppError.TooLarge -> Problem.Unexpected("too large")
    is AppError.BadResponse -> Problem.Unexpected(error.detail.ifBlank { "bad response" })
    is AppError.NotAllowed -> Problem.Unexpected(error.reason.name.lowercase())
    is AppError.Unknown -> Problem.Unexpected(error.cause::class.simpleName ?: "unexpected error")
}

/** Why a retryable [error] waits, for the queue to say. */
private fun waitReasonFor(error: AppError): WaitReason = when (error) {
    AppError.ServerNotAnswering -> WaitReason.SERVER_SLOW
    is AppError.RateLimited -> WaitReason.SERVER_BUSY
    is AppError.ServerTrouble -> WaitReason.SERVER_UNAVAILABLE
    else -> WaitReason.OFFLINE
}
