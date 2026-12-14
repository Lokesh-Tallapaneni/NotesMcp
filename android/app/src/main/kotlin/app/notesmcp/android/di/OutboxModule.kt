package app.notesmcp.android.di

import android.content.Context
import androidx.room.withTransaction
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.core.time.ServerTimeClock
import app.notesmcp.android.core.time.UuidIdGenerator
import app.notesmcp.android.data.local.AppDatabase
import app.notesmcp.android.data.outbox.AgentPostQueue
import app.notesmcp.android.data.outbox.DefaultOutboxRepository
import app.notesmcp.android.data.outbox.OutboxEnvironment
import app.notesmcp.android.data.outbox.OutboxProcessor
import app.notesmcp.android.data.outbox.OutboxRepository
import app.notesmcp.android.data.outbox.OutboxWindow
import app.notesmcp.android.data.outbox.Transactor
import app.notesmcp.android.data.outbox.WorkManagerOutboxKick
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.data.repository.SessionRepository
import app.notesmcp.android.domain.outbox.QueuedChange
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map

/** Changes made offline: the queue, the worker that sends it, and the nudge that starts that worker. */
class OutboxModule(
    context: Context,
    api: NotesApi,
    database: AppDatabase,
    clock: AppClock,
    serverTime: ServerTimeClock,
    session: SessionRepository,
    afterSend: suspend () -> Unit
) {
    val kick = WorkManagerOutboxKick(context)

    val processor = OutboxProcessor(
        api = api,
        outbox = database.outboxDao(),
        items = database.itemDao(),
        clock = serverTime,
        json = ApiClient.defaultJson,
        onUnauthorized = { session.markKeyRejected() },
        afterItemSent = afterSend,
        staleAfter = { OutboxWindow.staleAfter(session.account.value?.idempotencyDays) }
    )

    private val environment = OutboxEnvironment(clock, UuidIdGenerator)

    private val canWrite = { session.account.value?.canWrite == true }

    /** Messages to agent chats, queued like every other write. */
    val agentPosts = AgentPostQueue(database.outboxDao(), environment, ApiClient.defaultJson, canWrite, kick)

    val repository: OutboxRepository = DefaultOutboxRepository(
        outbox = database.outboxDao(),
        items = database.itemDao(),
        transactor = object : Transactor {
            override suspend fun <T> run(block: suspend () -> T): T = database.withTransaction { block() }
        },
        env = environment,
        api = api,
        canWrite = canWrite,
        kick = kick,
        afterItemFound = afterSend
    )

    /** The person's queued changes to existing items, laid over what the item page shows. */
    val queuedChanges: Flow<List<QueuedChange>> = repository.actions.map { rows -> rows.mapNotNull { it.change } }
}
