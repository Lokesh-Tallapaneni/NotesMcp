package app.notesmcp.android.data.outbox

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.core.time.IdGenerator
import app.notesmcp.android.data.local.ItemDao
import app.notesmcp.android.data.local.ItemEntity
import app.notesmcp.android.data.local.ItemStatusEntity
import app.notesmcp.android.data.local.OutboxDao
import app.notesmcp.android.data.local.OutboxEntity
import app.notesmcp.android.data.local.OutboxState
import app.notesmcp.android.data.local.OutboxType
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.outbox.CheckOutcome
import app.notesmcp.android.domain.outbox.NewItem
import app.notesmcp.android.domain.outbox.OutboxAction
import java.time.Instant
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json

/** What taking back a capture comes to, given how far its create got. */
sealed interface Withdrawal {
    /** Never sent: the queued create was removed and nothing exists on the server. */
    data object Dropped : Withdrawal

    /** The server has the item: archive it. */
    data class Sent(val serverId: String) : Withdrawal

    /** Sent or being sent, with no answer yet: ask again once the result is in. */
    data object InFlight : Withdrawal
}

internal fun withdrawalFor(state: String, firstSentAt: Long?, serverId: String?): Withdrawal = when {
    serverId != null -> Withdrawal.Sent(serverId)
    firstSentAt == null && state == OutboxState.PENDING.name -> Withdrawal.Dropped
    else -> Withdrawal.InFlight
}

/** Asks the background worker to send the queue soon. */
fun interface OutboxKick {
    fun kick()
}

/** Runs several database changes as one transaction. */
/** The time and id sources, grouped so tests can pin both. */
class OutboxEnvironment(val clock: AppClock, val ids: IdGenerator)

interface Transactor {
    suspend fun <T> run(block: suspend () -> T): T
}

interface OutboxRepository {
    val actions: Flow<List<OutboxAction>>
    val openCount: Flow<Int>

    /** Queues a task or note. Works with no connection; returns the temporary id the screens use. */
    suspend fun createItem(item: NewItem): AppResult<String>

    suspend fun createProject(name: String): AppResult<String>

    suspend fun createTag(name: String): AppResult<Unit>

    /**
     * Queues a change to an item that exists on the server (complete, reopen, snooze, unsnooze, due date) while
     * offline. The lists show it at once; a later change of the same kind to the same item replaces it.
     */
    suspend fun queueChange(itemId: String, action: ItemAction): AppResult<Unit>

    /** Pending items are the one thing that can be edited offline, because they exist only on the phone. */
    suspend fun renamePending(localRef: String, title: String): AppResult<Unit>

    /**
     * Takes back a capture: a create that has not been sent is dropped, one that reached the server returns the
     * server's id so the caller can archive it, and one being sent right now is [Withdrawal.InFlight]: the caller
     * waits for the result. Fails with NotFound when nothing is queued under [localRef].
     */
    suspend fun withdrawCreate(localRef: String): AppResult<Withdrawal>

    suspend fun discard(id: Long)

    suspend fun retry(id: Long)

    suspend fun sendAnyway(id: Long)

    /** Send a queued Complete again with force, for a task that still waits on other items. */
    suspend fun completeAnyway(id: Long)

    /** Send a queued change again without its version, over what changed elsewhere since. */
    suspend fun applyAnyway(id: Long)

    suspend fun createWithoutProject(id: Long)

    suspend fun check(id: Long): AppResult<CheckOutcome>
}

class DefaultOutboxRepository(
    private val outbox: OutboxDao,
    private val items: ItemDao,
    private val transactor: Transactor,
    private val env: OutboxEnvironment,
    private val api: NotesApi,
    private val canWrite: () -> Boolean,
    private val kick: OutboxKick,
    private val afterItemFound: suspend () -> Unit = {}
) : OutboxRepository {
    override val actions: Flow<List<OutboxAction>> = outbox.observeOpen().map { rows -> rows.map { it.toAction(json) } }
    override val openCount: Flow<Int> = outbox.observeOpenCount()

    private val json: Json = ApiClient.defaultJson

    private val ids: IdGenerator = env.ids

    private fun now() = env.clock.now().toEpochMilli()

    override suspend fun createItem(item: NewItem): AppResult<String> {
        val blocked = rejection(item.title)
        if (blocked != null) return AppResult.Failure(blocked)
        val localRef = LOCAL_PREFIX + ids.newId()
        val title = item.title.trim()
        val payload = item.toPayload(title)
        val stamp = Instant.ofEpochMilli(now()).toString()
        transactor.run {
            outbox.insert(
                newRow(OutboxType.CREATE_ITEM, json.encodeToString(ItemPayload.serializer(), payload), localRef)
            )
            items.savePending(
                ItemEntity(
                    id = localRef,
                    title = title,
                    isTask = item.isTask,
                    done = false,
                    dueAt = item.due,
                    projectName = item.projectName,
                    source = "local",
                    priority = item.priority?.name?.lowercase(),
                    updatedAt = stamp,
                    pending = true,
                    syncedAt = now()
                ),
                if (item.isTask) ItemStatusEntity(localRef, TaskStatus.OPEN.name, 0, 0, 0) else null,
                item.tags
            )
        }
        kick.kick()
        return AppResult.Success(localRef)
    }

    override suspend fun createProject(name: String): AppResult<String> {
        val blocked = rejection(name)
        if (blocked != null) return AppResult.Failure(blocked)
        val localRef = LOCAL_PREFIX + ids.newId()
        outbox.insert(
            newRow(
                OutboxType.CREATE_PROJECT,
                json.encodeToString(NamePayload.serializer(), NamePayload(name.trim())),
                localRef
            )
        )
        kick.kick()
        return AppResult.Success(localRef)
    }

    override suspend fun createTag(name: String): AppResult<Unit> {
        val blocked = rejection(name)
        if (blocked != null) return AppResult.Failure(blocked)
        outbox.insert(
            newRow(
                OutboxType.CREATE_TAG,
                json.encodeToString(NamePayload.serializer(), NamePayload(name.trim())),
                LOCAL_PREFIX + ids.newId()
            )
        )
        kick.kick()
        return AppResult.Success(Unit)
    }

    private val changes = ItemChangeQueue(outbox, items, transactor, json, ids, ::newRow)

    override suspend fun queueChange(itemId: String, action: ItemAction): AppResult<Unit> {
        val result = changes.enqueue(itemId, action, canWrite())
        if (result is AppResult.Success) kick.kick()
        return result
    }

    private fun rejection(text: String): AppError? = when {
        !canWrite() -> AppError.NotAllowed(AppError.NotAllowed.Reason.READ_ONLY_KEY)
        text.isBlank() -> AppError.Validation("title", "must not be empty")
        else -> null
    }

    private fun newRow(type: OutboxType, payload: String, localRef: String) = env.newRow(type, payload, localRef)

    override suspend fun renamePending(localRef: String, title: String): AppResult<Unit> {
        if (title.isBlank()) return AppResult.Failure(AppError.Validation("title", "must not be empty"))
        val row = outbox.byLocalRef(localRef) ?: return AppResult.Failure(AppError.NotFound)
        if (row.firstSentAt != null) {
            return AppResult.Failure(AppError.NotAllowed(AppError.NotAllowed.Reason.PENDING_ITEM))
        }
        val payload = json.decodeFromString(ItemPayload.serializer(), row.payload).copy(title = title.trim())
        transactor.run {
            outbox.update(row.copy(payload = json.encodeToString(ItemPayload.serializer(), payload)))
            items.renamePending(localRef, title.trim(), Instant.ofEpochMilli(now()).toString())
        }
        return AppResult.Success(Unit)
    }

    override suspend fun withdrawCreate(localRef: String): AppResult<Withdrawal> {
        val row = outbox.byLocalRef(localRef) ?: return AppResult.Failure(AppError.NotFound)
        val withdrawal = withdrawalFor(row.state, row.firstSentAt, row.serverId)
        if (withdrawal == Withdrawal.Dropped) discard(row.id)
        return AppResult.Success(withdrawal)
    }

    override suspend fun discard(id: Long) {
        val row = outbox.get(id) ?: return
        transactor.run {
            if (row.type == OutboxType.CREATE_PROJECT.name) releaseDependants(row.localRef)
            if (row.type == OutboxType.CREATE_ITEM.name) items.discardPending(row.localRef)
            if (row.type == OutboxType.ITEM_ACTION.name) changes.restoreDisplay(row)
            outbox.delete(id)
        }
    }

    /** Tasks queued under a project that is being thrown away are sent without a project instead of waiting forever. */
    private suspend fun releaseDependants(projectRef: String) {
        outbox.payloadsLike("%$projectRef%").forEach { dependent ->
            if (dependent.type != OutboxType.CREATE_ITEM.name) return@forEach
            val payload = json.decodeFromString(ItemPayload.serializer(), dependent.payload)
            if (payload.projectRef == projectRef) {
                outbox.update(
                    dependent.copy(
                        payload = json.encodeToString(ItemPayload.serializer(), payload.copy(projectRef = null))
                    )
                )
            }
        }
    }

    override suspend fun retry(id: Long) {
        val row = outbox.get(id) ?: return
        outbox.update(row.copy(state = OutboxState.PENDING.name, nextAttemptAt = null, lastError = null))
        kick.kick()
    }

    override suspend fun sendAnyway(id: Long) {
        val row = outbox.get(id) ?: return
        outbox.update(
            row.copy(
                state = OutboxState.PENDING.name,
                nextAttemptAt = null,
                lastError = null,
                firstSentAt = null,
                idempotencyKey = ids.newId()
            )
        )
        kick.kick()
    }

    override suspend fun completeAnyway(id: Long) {
        val row = outbox.get(id) ?: return
        if (row.type != OutboxType.ITEM_ACTION.name) return
        val change = json.decodeFromString(ItemChangePayload.serializer(), row.payload).copy(force = true)
        outbox.update(
            row.copy(
                payload = json.encodeToString(ItemChangePayload.serializer(), change),
                state = OutboxState.PENDING.name,
                nextAttemptAt = null,
                lastError = null
            )
        )
        kick.kick()
    }

    override suspend fun applyAnyway(id: Long) {
        val row = outbox.get(id) ?: return
        if (row.type != OutboxType.ITEM_ACTION.name) return
        val change = json.decodeFromString(ItemChangePayload.serializer(), row.payload).copy(expectedUpdatedAt = null)
        outbox.update(
            row.copy(
                payload = json.encodeToString(ItemChangePayload.serializer(), change),
                state = OutboxState.PENDING.name,
                nextAttemptAt = null,
                lastError = null
            )
        )
        kick.kick()
    }

    override suspend fun createWithoutProject(id: Long) {
        val row = outbox.get(id) ?: return
        if (row.type != OutboxType.CREATE_ITEM.name) return
        val payload = json.decodeFromString(ItemPayload.serializer(), row.payload).copy(projectRef = null)
        outbox.update(
            row.copy(
                payload = json.encodeToString(ItemPayload.serializer(), payload),
                state = OutboxState.PENDING.name,
                nextAttemptAt = null,
                lastError = null
            )
        )
        kick.kick()
    }

    override suspend fun check(id: Long): AppResult<CheckOutcome> {
        val row = outbox.get(id) ?: return AppResult.Failure(AppError.NotFound)
        return when (val match = findOnServer(row)) {
            is AppResult.Failure -> match
            is AppResult.Success -> {
                val serverId = match.value
                if (serverId == null) {
                    AppResult.Success(CheckOutcome.NOT_FOUND)
                } else {
                    markFoundOnServer(row, serverId)
                    afterItemFound()
                    AppResult.Success(CheckOutcome.FOUND_ON_SERVER)
                }
            }
        }
    }

    /** The id the server already has for this action (an item created since it was first sent, or the name). */
    private suspend fun findOnServer(row: OutboxEntity): AppResult<String?> {
        val since = row.firstSentAt ?: return AppResult.Success(null)
        return when (OutboxType.valueOf(row.type)) {
            // A change sets a state, and a post has its idempotency key: neither can be matched by name.
            OutboxType.ITEM_ACTION, OutboxType.AGENT_POST -> AppResult.Success(null)
            OutboxType.CREATE_ITEM -> findItem(row, since)
            OutboxType.CREATE_PROJECT -> findNamed(row) { name ->
                api.projects().map { list -> list.projects.firstOrNull { sameName(it.name, name) }?.id }
            }
            OutboxType.CREATE_TAG -> findNamed(row) { name ->
                api.tags().map { list -> list.tags.firstOrNull { sameName(it.name, name) }?.name }
            }
        }
    }

    private suspend fun findItem(row: OutboxEntity, since: Long): AppResult<String?> {
        val title = json.decodeFromString(ItemPayload.serializer(), row.payload).title
        return when (val found = api.createdAfter(Instant.ofEpochMilli(since).toString())) {
            is AppResult.Failure -> found
            is AppResult.Success -> AppResult.Success(found.value.items.firstOrNull { it.title == title }?.id)
        }
    }

    private suspend fun findNamed(
        row: OutboxEntity,
        lookup: suspend (String) -> AppResult<String?>
    ): AppResult<String?> = lookup(json.decodeFromString(NamePayload.serializer(), row.payload).name)

    /** The server keeps tag names lower-case with hyphens, so a name matches ignoring case, spaces and hyphens. */
    private fun sameName(server: String, queued: String): Boolean = server.trim().replace(' ', '-')
        .equals(queued.trim().replace(' ', '-'), ignoreCase = true)

    /** Found on the server: an item with follow-ups still has to send them, so it goes back to the queue. */
    private suspend fun markFoundOnServer(row: OutboxEntity, serverId: String) {
        val hasFollowUps = row.type == OutboxType.CREATE_ITEM.name &&
            json.decodeFromString(ListSerializer(FollowUp.serializer()), row.followUps).isNotEmpty()
        if (hasFollowUps) {
            outbox.update(
                row.copy(state = OutboxState.PENDING.name, serverId = serverId, lastError = null, nextAttemptAt = null)
            )
            kick.kick()
            return
        }
        transactor.run {
            outbox.update(row.copy(state = OutboxState.DONE.name, serverId = serverId, lastError = null))
            items.discardPending(row.localRef)
        }
    }
}

/** What the create sends: the item with its due date, priority and repeat, so they are stored together. */
private fun NewItem.toPayload(title: String) = ItemPayload(
    title,
    body,
    projectRef,
    tags,
    isTask,
    due = due,
    priority = priority?.name?.lowercase(),
    repeat = repeat
)

/** Sends the queue again when a rejected key is replaced by one the server accepts (spec 5.3). */
suspend fun kickWhenKeyAccepted(keyRejected: Flow<Boolean>, kick: OutboxKick) {
    var wasRejected = false
    keyRejected.collect { rejected ->
        if (wasRejected && !rejected) kick.kick()
        wasRejected = rejected
    }
}

/** A new queue row, written before anything is sent, with the idempotency key every retry reuses (spec 7.5). */
internal fun OutboxEnvironment.newRow(type: OutboxType, payload: String, localRef: String) = OutboxEntity(
    type = type.name,
    payload = payload,
    idempotencyKey = ids.newId(),
    state = OutboxState.PENDING.name,
    attempts = 0,
    nextAttemptAt = null,
    lastError = null,
    firstSentAt = null,
    serverId = null,
    localRef = localRef,
    followUps = "[]",
    createdAt = clock.now().toEpochMilli()
)
