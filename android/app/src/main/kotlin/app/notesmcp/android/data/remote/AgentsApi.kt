package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.remote.dto.AgentKeysDto
import app.notesmcp.android.data.remote.dto.AgentRulesDto
import app.notesmcp.android.data.remote.dto.AgentSessionsDto
import app.notesmcp.android.data.remote.dto.AgentTurnsDto
import app.notesmcp.android.data.remote.dto.PairRequestDto
import app.notesmcp.android.data.remote.dto.RuleRequestDto
import app.notesmcp.android.domain.model.AgentMainAction
import kotlinx.serialization.json.JsonElement

/**
 * The Agents screen's calls: connected keys, review rules, and the agents NotesMCP runs (list, turns, start, stop,
 * restart, resume a paused pair). Creating an agent stays on the web.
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

    suspend fun turns(id: String): AppResult<AgentTurnsDto> =
        client.get(Endpoints.agentSessionTurns(id), strategy = AgentTurnsDto.serializer())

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
}
