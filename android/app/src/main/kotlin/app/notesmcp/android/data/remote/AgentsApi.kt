package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.remote.dto.AgentChatAskAnswerRequestDto
import app.notesmcp.android.data.remote.dto.AgentChatBodyRequestDto
import app.notesmcp.android.data.remote.dto.AgentChatDeclineRequestDto
import app.notesmcp.android.data.remote.dto.AgentChatIdsRequestDto
import app.notesmcp.android.data.remote.dto.AgentChatListDto
import app.notesmcp.android.data.remote.dto.AgentChatPostDto
import app.notesmcp.android.data.remote.dto.AgentChatPostRequestDto
import app.notesmcp.android.data.remote.dto.AgentChatSearchDto
import app.notesmcp.android.data.remote.dto.AgentChatStepsDto
import app.notesmcp.android.data.remote.dto.AgentChatUpdateRequestDto
import app.notesmcp.android.data.remote.dto.AgentChatViewDto
import app.notesmcp.android.data.remote.dto.AgentConversationLimitsDto
import app.notesmcp.android.data.remote.dto.AgentGroupCreateRequestDto
import app.notesmcp.android.data.remote.dto.AgentGroupCreatedDto
import app.notesmcp.android.data.remote.dto.AgentGroupPageDto
import app.notesmcp.android.data.remote.dto.AgentGroupUpdateRequestDto
import app.notesmcp.android.data.remote.dto.AgentGroupsViewDto
import app.notesmcp.android.data.remote.dto.AgentKeysDto
import app.notesmcp.android.data.remote.dto.AgentNewConversationDto
import app.notesmcp.android.data.remote.dto.AgentNewConversationRequestDto
import app.notesmcp.android.data.remote.dto.AgentPageDto
import app.notesmcp.android.data.remote.dto.AgentRulesDto
import app.notesmcp.android.data.remote.dto.AgentSessionCreateRequestDto
import app.notesmcp.android.data.remote.dto.AgentSessionCreatedDto
import app.notesmcp.android.data.remote.dto.AgentSessionsFormDto
import app.notesmcp.android.data.remote.dto.AgentsViewDto
import app.notesmcp.android.data.remote.dto.RuleRequestDto
import app.notesmcp.android.domain.model.AgentMainAction
import java.io.File
import kotlinx.serialization.KSerializer
import kotlinx.serialization.json.JsonElement

/**
 * The Agents screen's calls: connected keys, review rules, the agents NotesMCP runs (list, start, stop, restart,
 * resume a paused pair), adding one (never with full access from a phone) and the chats with them.
 */
class AgentsApi(private val client: ApiClient) {
    suspend fun keys(): AppResult<AgentKeysDto> =
        client.get(Endpoints.AGENT_CONNECTED_KEYS, strategy = AgentKeysDto.serializer())

    suspend fun rules(): AppResult<AgentRulesDto> =
        client.get(Endpoints.AGENT_RULES, strategy = AgentRulesDto.serializer())

    suspend fun setRule(rule: String, enabled: Boolean): AppResult<Unit> = client.patch(
        Endpoints.agentRule(rule),
        ApiClient.defaultJson.encodeToString(RuleRequestDto.serializer(), RuleRequestDto(enabled)),
        strategy = JsonElement.serializer()
    ).map { }

    suspend fun run(id: String, action: AgentMainAction): AppResult<Unit> {
        val path = when (action) {
            AgentMainAction.START -> Endpoints.agentSessionStart(id)
            AgentMainAction.STOP -> Endpoints.agentSessionStop(id)
            AgentMainAction.RESTART -> Endpoints.agentSessionRestart(id)
            AgentMainAction.STOP_ANSWER -> Endpoints.agentSessionStopAnswer(id)
        }
        return client.post(path, strategy = JsonElement.serializer()).map { }
    }

    /** The chats, or none marked not allowed when this key may not read them (only a person's admin key may). */
    suspend fun chats(): AppResult<AgentChatListDto> =
        when (val result = client.get(Endpoints.AGENT_CHAT_LIST, strategy = AgentChatListDto.serializer())) {
            is AppResult.Success -> result
            is AppResult.Failure -> when (result.error) {
                is AppError.Forbidden, is AppError.Refused ->
                    AppResult.Success(AgentChatListDto(emptyList(), emptyList(), allowed = false))
                else -> result
            }
        }

    /** The newest page of a chat, or with [before] (a post id) the page of posts before it. */
    suspend fun chatView(chatId: String, before: String? = null): AppResult<AgentChatViewDto> = client.get(
        Endpoints.agentChatView(chatId),
        query = before?.let { mapOf("before" to it) }.orEmpty(),
        strategy = AgentChatViewDto.serializer()
    )

    /** A group of agents; the answer is the group and its first conversation. */
    suspend fun createGroup(request: AgentGroupCreateRequestDto): AppResult<AgentGroupCreatedDto> = client.post(
        Endpoints.AGENT_GROUPS,
        encode(AgentGroupCreateRequestDto.serializer(), request),
        strategy = AgentGroupCreatedDto.serializer()
    )

    suspend fun updateGroup(groupId: String, request: AgentGroupUpdateRequestDto): AppResult<Unit> = client.patch(
        Endpoints.agentGroup(groupId),
        encode(AgentGroupUpdateRequestDto.serializer(), request),
        strategy = JsonElement.serializer()
    ).map { }

    suspend fun agentsView(): AppResult<AgentsViewDto> =
        client.get(Endpoints.AGENTS_VIEW, strategy = AgentsViewDto.serializer())

    suspend fun agentView(agentId: String): AppResult<AgentPageDto> =
        client.get(Endpoints.agentView(agentId), strategy = AgentPageDto.serializer())

    suspend fun groupsView(): AppResult<AgentGroupsViewDto> =
        client.get(Endpoints.AGENT_GROUPS_VIEW, strategy = AgentGroupsViewDto.serializer())

    suspend fun groupView(groupId: String): AppResult<AgentGroupPageDto> =
        client.get(Endpoints.agentGroupView(groupId), strategy = AgentGroupPageDto.serializer())

    suspend fun startAgentConversation(
        agentId: String,
        request: AgentNewConversationRequestDto
    ): AppResult<AgentNewConversationDto> = client.post(
        Endpoints.agentSessionConversations(agentId),
        encode(AgentNewConversationRequestDto.serializer(), request),
        strategy = AgentNewConversationDto.serializer()
    )

    suspend fun startGroupConversation(
        groupId: String,
        request: AgentNewConversationRequestDto
    ): AppResult<AgentNewConversationDto> = client.post(
        Endpoints.agentGroupConversations(groupId),
        encode(AgentNewConversationRequestDto.serializer(), request),
        strategy = AgentNewConversationDto.serializer()
    )

    suspend fun limits(): AppResult<AgentConversationLimitsDto> =
        client.get(Endpoints.AGENT_CONVERSATION_LIMITS, strategy = AgentConversationLimitsDto.serializer())

    suspend fun setLimits(limits: AgentConversationLimitsDto): AppResult<AgentConversationLimitsDto> = client.patch(
        Endpoints.AGENT_CONVERSATION_LIMITS,
        encode(AgentConversationLimitsDto.serializer(), limits),
        strategy = AgentConversationLimitsDto.serializer()
    )

    /** One post; [idempotencyKey] makes a repeat after a lost answer the same post. */
    suspend fun post(chatId: String, request: AgentChatPostRequestDto): AppResult<AgentChatPostDto> = client.post(
        Endpoints.agentChatPosts(chatId),
        encode(AgentChatPostRequestDto.serializer(), request),
        strategy = AgentChatPostDto.serializer()
    )

    /** Posts that contain [text], newest first, [within] "agents", "groups", "agent:<id>" or "group:<id>". */
    suspend fun search(text: String, within: String?): AppResult<AgentChatSearchDto> = client.get(
        Endpoints.AGENT_CHAT_SEARCH,
        query = listOfNotNull("q" to text, within?.let { "within" to it }).toMap(),
        strategy = AgentChatSearchDto.serializer()
    )

    /** What New agent offers: runtimes, folders agents use, and whether full access may be given here. */
    suspend fun newAgentForm(): AppResult<AgentSessionsFormDto> =
        client.get(Endpoints.AGENT_SESSIONS, strategy = AgentSessionsFormDto.serializer())

    suspend fun createAgent(request: AgentSessionCreateRequestDto): AppResult<AgentSessionCreatedDto> = client.post(
        Endpoints.AGENT_SESSIONS,
        encode(AgentSessionCreateRequestDto.serializer(), request),
        strategy = AgentSessionCreatedDto.serializer()
    )

    /** The whole chat as Markdown, written to [target]. */
    suspend fun export(chatId: String, target: File, maxBytes: Long): AppResult<Unit> =
        client.download(Endpoints.agentChatExport(chatId), target, maxBytes, { _, _ -> })

    suspend fun steps(postId: String): AppResult<AgentChatStepsDto> =
        client.get(Endpoints.agentChatPostSteps(postId), strategy = AgentChatStepsDto.serializer())

    suspend fun update(chatId: String, request: AgentChatUpdateRequestDto): AppResult<Unit> = client.patch(
        Endpoints.agentChat(chatId),
        encode(AgentChatUpdateRequestDto.serializer(), request),
        strategy = JsonElement.serializer()
    ).map { }

    suspend fun approve(messageIds: List<String>): AppResult<Unit> = client.post(
        Endpoints.AGENT_CHAT_MESSAGES_APPROVE,
        encode(AgentChatIdsRequestDto.serializer(), AgentChatIdsRequestDto(messageIds)),
        strategy = JsonElement.serializer()
    ).map { }

    suspend fun sendEdited(messageId: String, body: String): AppResult<Unit> = client.post(
        Endpoints.agentChatMessageSendEdited(messageId),
        encode(AgentChatBodyRequestDto.serializer(), AgentChatBodyRequestDto(body)),
        strategy = JsonElement.serializer()
    ).map { }

    /** You have seen [chatId] so far; its row stops showing as unread everywhere. */
    suspend fun markRead(chatId: String): AppResult<Unit> =
        client.post(Endpoints.agentChatRead(chatId), strategy = JsonElement.serializer()).map { }

    /** Stop the answer being written in [chatId] so your queued messages go next; 409 when none is. */
    suspend fun sendNow(chatId: String): AppResult<Unit> =
        client.post(Endpoints.agentChatSendNow(chatId), strategy = JsonElement.serializer()).map { }

    /** Stop every answer being written in [chatId]; 409 when none is. */
    suspend fun stopAnswers(chatId: String): AppResult<Unit> =
        client.post(Endpoints.agentChatStopAnswers(chatId), strategy = JsonElement.serializer()).map { }

    /** Allow or deny the tool call an agent in [chatId] waits on; 409 when it no longer waits. */
    suspend fun answerAsk(chatId: String, askId: String, allow: Boolean): AppResult<Unit> = client.post(
        Endpoints.agentChatAsk(chatId, askId),
        encode(AgentChatAskAnswerRequestDto.serializer(), AgentChatAskAnswerRequestDto(allow)),
        strategy = JsonElement.serializer()
    ).map { }

    /** Don't send a held message; [reason], when given, reaches the agent that wrote it. */
    suspend fun decline(messageId: String, reason: String? = null): AppResult<Unit> = client.post(
        Endpoints.agentChatMessageDecline(messageId),
        encode(AgentChatDeclineRequestDto.serializer(), AgentChatDeclineRequestDto(reason?.takeIf { it.isNotBlank() })),
        strategy = JsonElement.serializer()
    ).map { }

    suspend fun editQueued(messageId: String, body: String): AppResult<Unit> = client.patch(
        Endpoints.agentChatMessage(messageId),
        encode(AgentChatBodyRequestDto.serializer(), AgentChatBodyRequestDto(body)),
        strategy = JsonElement.serializer()
    ).map { }

    suspend fun removeQueued(messageId: String): AppResult<Unit> =
        client.delete(Endpoints.agentChatMessage(messageId), strategy = JsonElement.serializer()).map { }

    private fun <T> encode(serializer: KSerializer<T>, value: T): String =
        ApiClient.defaultJson.encodeToString(serializer, value)
}
