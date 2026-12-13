package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.local.SnapshotDao
import app.notesmcp.android.data.mapper.toChatList
import app.notesmcp.android.data.mapper.toChatView
import app.notesmcp.android.data.mapper.toStep
import app.notesmcp.android.data.outbox.AgentPostQueue
import app.notesmcp.android.data.remote.AgentsApi
import app.notesmcp.android.data.remote.dto.AgentChatListDto
import app.notesmcp.android.data.remote.dto.AgentChatModeRequestDto
import app.notesmcp.android.data.remote.dto.AgentChatViewDto
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatList
import app.notesmcp.android.domain.model.ChatMode
import app.notesmcp.android.domain.model.ChatPost
import app.notesmcp.android.domain.model.ChatView
import app.notesmcp.android.domain.model.TurnStep
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.flow.Flow
import kotlinx.serialization.json.Json

/**
 * The chats with agents: the list and each open chat are saved like other answers so they draw offline; a message
 * you write goes through the outbox ([AgentPostQueue]); approvals and queue edits are sent at once.
 */
class AgentSessionsRepository(
    private val api: AgentsApi,
    private val posts: AgentPostQueue,
    private val snapshots: SnapshotDao,
    private val json: Json,
    private val clock: AppClock,
    private val work: CoroutineDispatcher
) {
    fun chatList(): Resource<ChatList> = DispatchedResource(
        CachedResource(
            "agent-chats",
            AgentChatListDto.serializer(),
            snapshots,
            json,
            clock,
            { api.chats() },
            toDomain = { it.toChatList() }
        ),
        work
    )

    /** One chat, dropped when the server no longer has it (a group deleted elsewhere). */
    fun chatView(chatId: String): Resource<ChatView> = DispatchedResource(
        CachedResource(
            "agent-chat-$chatId",
            AgentChatViewDto.serializer(),
            snapshots,
            json,
            clock,
            { api.chatView(chatId) },
            toDomain = { it.toChatView() },
            forgetWhenGone = true
        ),
        work
    )

    /** Your messages to [chatId] still on this phone; the chat draws them after the server's posts. */
    fun queuedOnPhone(chatId: String): Flow<List<ChatPost>> = posts.observe(chatId)

    suspend fun post(chat: Chat, body: String, replyTo: String? = null): AppResult<Unit> =
        posts.enqueue(chat.id, chat.title, body, replyTo)

    /** The steps an agent's answer took, read when you open its "n steps". */
    suspend fun steps(postId: String): AppResult<List<TurnStep>> =
        api.steps(postId).map { page -> page.items.map { it.toStep() } }

    suspend fun setMode(chatId: String, mode: ChatMode, sendWaiting: Boolean): AppResult<Unit> =
        api.setMode(chatId, AgentChatModeRequestDto(mode.name.lowercase(), sendWaiting))

    suspend fun approve(messageIds: List<String>): AppResult<Unit> = api.approve(messageIds)

    suspend fun sendEdited(messageId: String, body: String): AppResult<Unit> = api.sendEdited(messageId, body)

    suspend fun decline(messageId: String): AppResult<Unit> = api.decline(messageId)

    suspend fun editQueued(messageId: String, body: String): AppResult<Unit> = api.editQueued(messageId, body)

    suspend fun removeQueued(messageId: String): AppResult<Unit> = api.removeQueued(messageId)
}
