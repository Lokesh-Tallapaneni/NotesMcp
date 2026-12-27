package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.remote.dto.AgentRunPageDto
import app.notesmcp.android.data.remote.dto.AgentRunsViewDto
import app.notesmcp.android.data.remote.dto.AutomationOverviewDto
import kotlinx.serialization.json.JsonElement

/** The runs of automations that ask an agent, on the Agents screen: list, one run, Run, Skip, what one did. */
class AgentRunsApi(private val client: ApiClient) {
    /** Every automation's latest runs, or with [automationId] all the kept runs of that one. */
    suspend fun runs(automationId: String? = null): AppResult<AgentRunsViewDto> = client.get(
        Endpoints.AGENT_RUNS_VIEW,
        query = automationId?.let { mapOf("automation_id" to it) }.orEmpty(),
        strategy = AgentRunsViewDto.serializer()
    )

    suspend fun run(runId: String): AppResult<AgentRunPageDto> =
        client.get(Endpoints.agentRunView(runId), strategy = AgentRunPageDto.serializer())

    /** The run as it stands now: started, or waiting for its turn. */
    suspend fun start(runId: String): AppResult<AgentRunPageDto> =
        client.post(Endpoints.agentRunStart(runId), strategy = AgentRunPageDto.serializer())

    /** Runs a failed or stopped run again: the new run. */
    suspend fun again(runId: String): AppResult<AgentRunPageDto> =
        client.post(Endpoints.agentRunAgain(runId), strategy = AgentRunPageDto.serializer())

    suspend fun skip(runId: String): AppResult<Unit> =
        client.post(Endpoints.agentRunSkip(runId), strategy = JsonElement.serializer()).map { }

    suspend fun overview(automationId: String): AppResult<AutomationOverviewDto> =
        client.get(Endpoints.automationView(automationId), strategy = AutomationOverviewDto.serializer())
}
