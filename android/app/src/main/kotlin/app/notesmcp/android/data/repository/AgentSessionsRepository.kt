package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.local.SnapshotDao
import app.notesmcp.android.data.mapper.toAgentPage
import app.notesmcp.android.data.mapper.toAgentsView
import app.notesmcp.android.data.mapper.toChat
import app.notesmcp.android.data.mapper.toChatList
import app.notesmcp.android.data.mapper.toChatView
import app.notesmcp.android.data.mapper.toForm
import app.notesmcp.android.data.mapper.toGroupPage
import app.notesmcp.android.data.mapper.toGroupsView
import app.notesmcp.android.data.mapper.toHits
import app.notesmcp.android.data.mapper.toLimits
import app.notesmcp.android.data.mapper.toNewConversation
import app.notesmcp.android.data.mapper.toRequest
import app.notesmcp.android.data.mapper.toStep
import app.notesmcp.android.data.outbox.AgentPostQueue
import app.notesmcp.android.data.remote.AgentsApi
import app.notesmcp.android.data.remote.dto.AgentChatListDto
import app.notesmcp.android.data.remote.dto.AgentChatUpdateRequestDto
import app.notesmcp.android.data.remote.dto.AgentChatViewDto
import app.notesmcp.android.data.remote.dto.AgentConversationLimitsDto
import app.notesmcp.android.data.remote.dto.AgentGroupCreateRequestDto
import app.notesmcp.android.data.remote.dto.AgentGroupPageDto
import app.notesmcp.android.data.remote.dto.AgentGroupsViewDto
import app.notesmcp.android.data.remote.dto.AgentNewConversationRequestDto
import app.notesmcp.android.data.remote.dto.AgentPageDto
import app.notesmcp.android.data.remote.dto.AgentsViewDto
import app.notesmcp.android.domain.format.chatExportName
import app.notesmcp.android.domain.model.AgentPage
import app.notesmcp.android.domain.model.AgentsView
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatList
import app.notesmcp.android.domain.model.ChatMode
import app.notesmcp.android.domain.model.ChatPost
import app.notesmcp.android.domain.model.ChatSearchHit
import app.notesmcp.android.domain.model.ChatView
import app.notesmcp.android.domain.model.ConversationLimits
import app.notesmcp.android.domain.model.ConversationStart
import app.notesmcp.android.domain.model.GroupPage
import app.notesmcp.android.domain.model.GroupsView
import app.notesmcp.android.domain.model.NewAgent
import app.notesmcp.android.domain.model.NewAgentForm
import app.notesmcp.android.domain.model.NewConversation
import app.notesmcp.android.domain.model.TurnStep
import java.io.File
import java.time.ZoneId
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.flow.Flow
import kotlinx.serialization.json.Json

/** What one open chat reads and does; the chat screen's view model depends on this, not on the network. */
interface AgentChatStore {
    fun chatView(chatId: String): Resource<ChatView>

    fun queuedOnPhone(chatId: String): Flow<List<ChatPost>>

    /** [mentions]: agents picked from the @ menu, by prefix, so a rename before sending still tags them. */
    suspend fun post(
        chat: Chat,
        body: String,
        replyTo: String? = null,
        mentions: List<String> = emptyList()
    ): AppResult<Unit>

    suspend fun steps(postId: String): AppResult<List<TurnStep>>

    suspend fun setMode(chatId: String, mode: ChatMode, sendWaiting: Boolean): AppResult<Unit>

    suspend fun resume(chatId: String): AppResult<Unit>

    /** Hold a chat between agents: none of them takes a message in it until [resume]. */
    suspend fun pause(chatId: String): AppResult<Unit>

    suspend fun rename(chatId: String, name: String): AppResult<Unit>

    suspend fun approve(messageIds: List<String>): AppResult<Unit>

    suspend fun sendEdited(messageId: String, body: String): AppResult<Unit>

    suspend fun decline(messageId: String, reason: String? = null): AppResult<Unit>

    suspend fun markRead(chatId: String): AppResult<Unit>

    suspend fun editQueued(messageId: String, body: String): AppResult<Unit>

    suspend fun removeQueued(messageId: String): AppResult<Unit>

    /** Stop the answer being written in [chatId] so your queued messages are the agent's next turn. */
    suspend fun sendNow(chatId: String): AppResult<Unit>

    /** Stop every answer being written in [chatId], keeping what each agent wrote. */
    suspend fun stopAnswers(chatId: String): AppResult<Unit>

    suspend fun answerAsk(chatId: String, askId: String, allow: Boolean): AppResult<Unit>

    /** The page of posts before [before]; not saved, since the open chat keeps only its newest page. */
    suspend fun earlier(chatId: String, before: String): AppResult<ChatView>
}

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
) : AgentChatStore {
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

    /** The chat as a Markdown file under [folder], named as the server names it, to share from the phone. */
    suspend fun exportChat(chat: Chat, folder: File): AppResult<File> {
        val now = clock.now()
        val name = chatExportName(chat.title, now.atZone(ZoneId.systemDefault()).toLocalDate())
        val file = ExportFiles.fresh(folder, name, now.toEpochMilli())
        val result = api.export(chat.id, file, EXPORT_MAX_BYTES).map { file }
        if (result is AppResult.Failure) file.parentFile?.deleteRecursively()
        return result
    }

    /**
     * Posts that contain [text] [within] one tab or one agent's or group's conversations, read from the server
     * each time: the phone saves no message text to search.
     */
    suspend fun searchChats(text: String, within: String?): AppResult<List<ChatSearchHit>> =
        api.search(text, within).map { it.toHits() }

    /** What New agent offers, read when it opens: runtimes and folders change on the server's computer. */
    suspend fun newAgentForm(): AppResult<NewAgentForm> = api.newAgentForm().map { it.toForm() }

    /** Adds an agent and starts it; answers its name as the server stored it. */
    suspend fun createAgent(agent: NewAgent): AppResult<String> = api.createAgent(agent.toRequest()).map { it.name }

    /** One chat, dropped when the server no longer has it (a group deleted elsewhere). */
    override fun chatView(chatId: String): Resource<ChatView> = DispatchedResource(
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
    override fun queuedOnPhone(chatId: String): Flow<List<ChatPost>> = posts.observe(chatId)

    override suspend fun post(chat: Chat, body: String, replyTo: String?, mentions: List<String>): AppResult<Unit> =
        posts.enqueue(chat.id, chat.title, body, replyTo, mentions)

    /** The steps an agent's answer took, read when you open its "n steps". */
    override suspend fun steps(postId: String): AppResult<List<TurnStep>> =
        api.steps(postId).map { page -> page.items.map { it.toStep() } }

    override suspend fun setMode(chatId: String, mode: ChatMode, sendWaiting: Boolean): AppResult<Unit> =
        api.update(chatId, AgentChatUpdateRequestDto(mode = mode.name.lowercase(), sendWaiting = sendWaiting))

    override suspend fun resume(chatId: String): AppResult<Unit> =
        api.update(chatId, AgentChatUpdateRequestDto(paused = false))

    override suspend fun pause(chatId: String): AppResult<Unit> =
        api.update(chatId, AgentChatUpdateRequestDto(paused = true))

    override suspend fun rename(chatId: String, name: String): AppResult<Unit> =
        api.update(chatId, AgentChatUpdateRequestDto(name = name))

    override suspend fun earlier(chatId: String, before: String): AppResult<ChatView> =
        api.chatView(chatId, before).map { it.toChatView() }

    /** A group of [members] (agents' key prefixes); the answer is its first conversation, opened at once. */
    suspend fun createGroup(name: String, members: List<String>, mode: ChatMode): AppResult<Chat> =
        api.createGroup(AgentGroupCreateRequestDto(name, members, mode.name.lowercase())).map { it.chat.toChat() }

    /** The agents this server runs, each with its conversations counted, saved to draw offline. */
    fun agentsView(): Resource<AgentsView> = DispatchedResource(
        CachedResource(
            "agents-view",
            AgentsViewDto.serializer(),
            snapshots,
            json,
            clock,
            { api.agentsView() },
            toDomain = { it.toAgentsView() }
        ),
        work
    )

    fun groupsView(): Resource<GroupsView> = DispatchedResource(
        CachedResource(
            "agent-groups-view",
            AgentGroupsViewDto.serializer(),
            snapshots,
            json,
            clock,
            { api.groupsView() },
            toDomain = { it.toGroupsView() }
        ),
        work
    )

    /** One agent's conversations, dropped when the agent is removed elsewhere. */
    fun agentPage(agentId: String): Resource<AgentPage> = DispatchedResource(
        CachedResource(
            "agent-page-$agentId",
            AgentPageDto.serializer(),
            snapshots,
            json,
            clock,
            { api.agentView(agentId) },
            toDomain = { it.toAgentPage() },
            forgetWhenGone = true
        ),
        work
    )

    fun groupPage(groupId: String): Resource<GroupPage> = DispatchedResource(
        CachedResource(
            "agent-group-page-$groupId",
            AgentGroupPageDto.serializer(),
            snapshots,
            json,
            clock,
            { api.groupView(groupId) },
            toDomain = { it.toGroupPage() },
            forgetWhenGone = true
        ),
        work
    )

    suspend fun startAgentConversation(
        agentId: String,
        title: String?,
        start: ConversationStart
    ): AppResult<NewConversation> =
        api.startAgentConversation(agentId, newConversation(title, start)).map { it.toNewConversation() }

    suspend fun startGroupConversation(
        groupId: String,
        title: String?,
        start: ConversationStart
    ): AppResult<NewConversation> =
        api.startGroupConversation(groupId, newConversation(title, start)).map { it.toNewConversation() }

    suspend fun limits(): AppResult<ConversationLimits> = api.limits().map { it.toLimits() }

    suspend fun setLimits(limits: ConversationLimits): AppResult<ConversationLimits> =
        api.setLimits(AgentConversationLimitsDto(limits.idleMinutes, limits.atOnce)).map { it.toLimits() }

    override suspend fun approve(messageIds: List<String>): AppResult<Unit> = api.approve(messageIds)

    override suspend fun sendEdited(messageId: String, body: String): AppResult<Unit> = api.sendEdited(messageId, body)

    override suspend fun decline(messageId: String, reason: String?): AppResult<Unit> = api.decline(messageId, reason)

    override suspend fun markRead(chatId: String): AppResult<Unit> = api.markRead(chatId)

    override suspend fun editQueued(messageId: String, body: String): AppResult<Unit> = api.editQueued(messageId, body)

    override suspend fun removeQueued(messageId: String): AppResult<Unit> = api.removeQueued(messageId)

    override suspend fun sendNow(chatId: String): AppResult<Unit> = api.sendNow(chatId)

    override suspend fun stopAnswers(chatId: String): AppResult<Unit> = api.stopAnswers(chatId)

    override suspend fun answerAsk(chatId: String, askId: String, allow: Boolean): AppResult<Unit> =
        api.answerAsk(chatId, askId, allow)
}

private const val EXPORT_MAX_BYTES = 20L * 1024 * 1024

private fun newConversation(title: String?, start: ConversationStart) =
    AgentNewConversationRequestDto(title?.trim()?.ifEmpty { null }, start.name.lowercase())
