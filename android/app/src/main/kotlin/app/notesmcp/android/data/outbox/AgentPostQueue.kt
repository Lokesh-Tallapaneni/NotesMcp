package app.notesmcp.android.data.outbox

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.local.OutboxDao
import app.notesmcp.android.data.local.OutboxEntity
import app.notesmcp.android.data.local.OutboxState
import app.notesmcp.android.data.local.OutboxType
import app.notesmcp.android.domain.model.ChatPost
import java.time.Instant
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map
import kotlinx.serialization.json.Json

/**
 * Messages to agent chats go through the outbox like every other write: queued first, so one typed offline is sent on
 * reconnect, and sent with its idempotency key, so a retry after a lost answer is still one message.
 */
class AgentPostQueue(
    private val outbox: OutboxDao,
    private val env: OutboxEnvironment,
    private val json: Json,
    private val canWrite: () -> Boolean,
    private val kick: OutboxKick
) {
    suspend fun enqueue(
        chatId: String,
        chatTitle: String,
        body: String,
        replyTo: String?,
        mentions: List<String> = emptyList()
    ): AppResult<Unit> {
        val text = body.trim()
        if (!canWrite()) return AppResult.Failure(AppError.NotAllowed(AppError.NotAllowed.Reason.READ_ONLY_KEY))
        if (text.isEmpty()) return AppResult.Failure(AppError.Validation("body", "must not be empty"))
        val payload = AgentPostPayload(chatId, chatTitle, text, replyTo, mentions)
        outbox.insert(
            env.newRow(
                OutboxType.AGENT_POST,
                json.encodeToString(AgentPostPayload.serializer(), payload),
                LOCAL_PREFIX + env.ids.newId()
            )
        )
        kick.kick()
        return AppResult.Success(Unit)
    }

    /** [chatId]'s messages still on this phone, oldest first, drawn as yours with the status Sending. */
    fun observe(chatId: String): Flow<List<ChatPost>> = outbox.observeOpen().map { rows ->
        rows.filter { it.type == OutboxType.AGENT_POST.name }.mapNotNull { row ->
            val payload = json.decodeFromString(AgentPostPayload.serializer(), row.payload)
            if (payload.chatId == chatId) row.toPost(payload) else null
        }
    }

    private fun OutboxEntity.toPost(payload: AgentPostPayload) = ChatPost(
        id = localRef,
        chatId = payload.chatId,
        author = "",
        authorPrefix = "",
        mine = true,
        body = payload.body,
        createdAt = Instant.ofEpochMilli(createdAt),
        replyTo = payload.replyTo,
        mentions = emptyList(),
        mentionsAll = false,
        held = null,
        editedBy = null,
        notice = false,
        recipients = emptyList(),
        steps = 0,
        queuedOnPhone = id,
        stuckOnPhone = state == OutboxState.NEEDS_ATTENTION.name
    )
}
