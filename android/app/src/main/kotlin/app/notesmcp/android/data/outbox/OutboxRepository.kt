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
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.outbox.ActionKind
import app.notesmcp.android.domain.outbox.ActionState
import app.notesmcp.android.domain.outbox.CheckOutcome
import app.notesmcp.android.domain.outbox.NewItem
import app.notesmcp.android.domain.outbox.OutboxAction
import app.notesmcp.android.domain.outbox.Problem
import java.time.Instant
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json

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

    /** Pending items are the one thing that can be edited offline, because they exist only on the phone. */
    suspend fun renamePending(localRef: String, title: String): AppResult<Unit>

    suspend fun discard(id: Long)

    suspend fun retry(id: Long)

    suspend fun sendAnyway(id: Long)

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
    override val actions: Flow<List<OutboxAction>> = outbox.observeOpen().map { rows -> rows.map(::toAction) }
    override val openCount: Flow<Int> = outbox.observeOpenCount()

    private val json: Json = ApiClient.defaultJson

    private val ids: IdGenerator = env.ids

    private fun now() = env.clock.now().toEpochMilli()

    override suspend fun createItem(item: NewItem): AppResult<String> {
        val blocked = rejection(item.title)
        if (blocked != null) return AppResult.Failure(blocked)
        val localRef = LOCAL_PREFIX + ids.newId()
        val title = item.title.trim()
        val payload = ItemPayload(title, item.body, item.projectRef, item.tags, item.isTask)
        val followUps = listOfNotNull(
            item.due?.let { FollowUp(FollowUp.DUE, it) },
            item.priority?.let { FollowUp(FollowUp.PRIORITY, it.name.lowercase()) }
        )
        val stamp = Instant.ofEpochMilli(now()).toString()
        transactor.run {
            outbox.insert(
                newRow(OutboxType.CREATE_ITEM, json.encodeToString(ItemPayload.serializer(), payload), localRef)
                    .copy(followUps = json.encodeToString(ListSerializer(FollowUp.serializer()), followUps))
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

    private fun rejection(text: String): AppError? = when {
        !canWrite() -> AppError.NotAllowed(AppError.NotAllowed.Reason.READ_ONLY_KEY)
        text.isBlank() -> AppError.Validation("title", "must not be empty")
        else -> null
    }

    private fun newRow(type: OutboxType, payload: String, localRef: String) = OutboxEntity(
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
        createdAt = now()
    )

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

    override suspend fun discard(id: Long) {
        val row = outbox.get(id) ?: return
        transactor.run {
            if (row.type == OutboxType.CREATE_PROJECT.name) releaseDependants(row.localRef)
            if (row.type == OutboxType.CREATE_ITEM.name) items.discardPending(row.localRef)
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

    private fun toAction(row: OutboxEntity): OutboxAction {
        val kind = when (OutboxType.valueOf(row.type)) {
            OutboxType.CREATE_ITEM -> ActionKind.ITEM
            OutboxType.CREATE_PROJECT -> ActionKind.PROJECT
            OutboxType.CREATE_TAG -> ActionKind.TAG
        }
        val title = when (kind) {
            ActionKind.ITEM -> json.decodeFromString(ItemPayload.serializer(), row.payload).title
            else -> json.decodeFromString(NamePayload.serializer(), row.payload).name
        }
        return OutboxAction(
            id = row.id,
            kind = kind,
            title = title,
            localRef = row.localRef,
            state = ActionState.valueOf(row.state.takeIf { it != OutboxState.DONE.name } ?: OutboxState.PENDING.name),
            problem = Problem.decode(row.lastError),
            attempts = row.attempts,
            sentBefore = row.firstSentAt != null
        )
    }
}

/** Sends the queue again when a rejected key is replaced by one the server accepts (spec 5.3). */
suspend fun kickWhenKeyAccepted(keyRejected: Flow<Boolean>, kick: OutboxKick) {
    var wasRejected = false
    keyRejected.collect { rejected ->
        if (wasRejected && !rejected) kick.kick()
        wasRejected = rejected
    }
}
