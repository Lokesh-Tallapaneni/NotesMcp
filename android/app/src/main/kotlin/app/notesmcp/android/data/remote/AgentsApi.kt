package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.remote.dto.AgentChatBodyRequestDto
import app.notesmcp.android.data.remote.dto.AgentChatIdsRequestDto
import app.notesmcp.android.data.remote.dto.AgentChatListDto
import app.notesmcp.android.data.remote.dto.AgentChatModeRequestDto
import app.notesmcp.android.data.remote.dto.AgentChatPostDto
import app.notesmcp.android.data.remote.dto.AgentChatPostRequestDto
import app.notesmcp.android.data.remote.dto.AgentChatStepsDto
import app.notesmcp.android.data.remote.dto.AgentChatViewDto
import app.notesmcp.android.data.remote.dto.AgentKeysDto
import app.notesmcp.android.data.remote.dto.AgentRulesDto
import app.notesmcp.android.data.remote.dto.AgentSessionsDto
import app.notesmcp.android.data.remote.dto.PairRequestDto
import app.notesmcp.android.data.remote.dto.RuleRequestDto
import app.notesmcp.android.domain.model.AgentMainAction
import kotlinx.serialization.KSerializer
import kotlinx.serialization.json.JsonElement

/**
 * The Agents screen's calls: connected keys, review rules, the agents NotesMCP runs (list, start, stop, restart,
 * resume a paused pair) and the chats with them. Creating an agent stays on the web.
 */
class AgentsApi(private val client: ApiClient) {
    suspend fun keys(): AppResult<AgentKeysDto> =
        client.get(Endpoints.AGENT_CONNECTED_KEYS, strategy = AgentKeysDto.serializer())

    suspend fun rules(): AppResult<AgentRulesDto> =
        client.get(Endpoints.AGENT_RULES, strategy = AgentRulesDto.serializer())

    suspend fun setRule(rule: String, enabled: Boolean): AppResult<Unit> = client.post(
        Endpoints.AGENT_RULES,
        ApiClient.defaultJson.encodeToString(RuleRequestDto.serializer(), RuleRequestDto(rule, enabled)),
        strategy = JsonElement.serializer()
    ).map { }

    /** The agents NotesMCP runs, or null when this key may not manage them (only a person's admin key may). */
    suspend fun sessionsIfAllowed(): AppResult<AgentSessionsDto?> =
        when (val result = client.get(Endpoints.AGENT_SESSIONS, strategy = AgentSessionsDto.serializer())) {
            is AppResult.Success -> result
            is AppResult.Failure -> when (result.error) {
                is AppError.Forbidden, is AppError.Refused -> AppResult.Success(null)
                else -> result
            }
        }

    suspend fun run(id: String, action: AgentMainAction): AppResult<Unit> {
        val path = when (action) {
            AgentMainAction.START -> Endpoints.agentSessionStart(id)
            AgentMainAction.STOP -> Endpoints.agentSessionStop(id)
            AgentMainAction.RESTART -> Endpoints.agentSessionRestart(id)
        }
        return client.post(path, strategy = JsonElement.serializer()).map { }
    }

    suspend fun resumePair(pair: String): AppResult<Unit> = client.post(
        Endpoints.AGENT_PAIRS_RESUME,
        ApiClient.defaultJson.encodeToString(PairRequestDto.serializer(), PairRequestDto(pair)),
        strategy = JsonElement.serializer()
    ).map { }

    suspend fun chats(): AppResult<AgentChatListDto> =
        client.get(Endpoints.AGENT_CHAT_LIST, strategy = AgentChatListDto.serializer())

    suspend fun chatView(chatId: String): AppResult<AgentChatViewDto> =
        client.get(Endpoints.agentChatView(chatId), strategy = AgentChatViewDto.serializer())

    /** One post; [idempotencyKey] makes a repeat after a lost answer the same post. */
    suspend fun post(chatId: String, request: AgentChatPostRequestDto): AppResult<AgentChatPostDto> = client.post(
        Endpoints.agentChatPosts(chatId),
        encode(AgentChatPostRequestDto.serializer(), request),
        strategy = AgentChatPostDto.serializer()
    )

    suspend fun steps(postId: String): AppResult<AgentChatStepsDto> =
        client.get(Endpoints.agentChatPostSteps(postId), strategy = AgentChatStepsDto.serializer())

    suspend fun setMode(chatId: String, request: AgentChatModeRequestDto): AppResult<Unit> = client.patch(
        Endpoints.agentChat(chatId),
        encode(AgentChatModeRequestDto.serializer(), request),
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

    suspend fun decline(messageId: String): AppResult<Unit> =
        client.post(Endpoints.agentChatMessageDecline(messageId), strategy = JsonElement.serializer()).map { }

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
