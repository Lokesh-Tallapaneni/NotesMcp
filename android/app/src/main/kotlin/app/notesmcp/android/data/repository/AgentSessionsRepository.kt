package app.notesmcp.android.data.repository

import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.local.SnapshotDao
import app.notesmcp.android.data.mapper.toTurn
import app.notesmcp.android.data.remote.AgentsApi
import app.notesmcp.android.data.remote.dto.AgentTurnsDto
import app.notesmcp.android.domain.model.AgentTurn
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.serialization.json.Json

/** A running agent's turns, saved per agent like other answers; the list itself is part of the Agents answer. */
class AgentSessionsRepository(
    private val api: AgentsApi,
    private val snapshots: SnapshotDao,
    private val json: Json,
    private val clock: AppClock,
    private val work: CoroutineDispatcher
) {
    /** The newest turns of [agentId], dropped when the agent is deleted. */
    fun turns(agentId: String): Resource<List<AgentTurn>> = DispatchedResource(
        CachedResource(
            "agent-turns-$agentId",
            AgentTurnsDto.serializer(),
            snapshots,
            json,
            clock,
            { api.turns(agentId) },
            toDomain = { page -> page.items.map { it.toTurn() } },
            forgetWhenGone = true
        ),
        work
    )
}
