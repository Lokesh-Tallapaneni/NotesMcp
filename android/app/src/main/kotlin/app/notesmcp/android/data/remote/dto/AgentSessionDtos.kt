package app.notesmcp.android.data.remote.dto

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/** The agents this server runs, and whether this device may create them. */
@Serializable
data class AgentSessionsDto(
    val items: List<AgentSessionDto>,
    @SerialName("can_manage") val canManage: Boolean,
    @SerialName("pair_limit") val pairLimit: Int
)

@Serializable
data class AgentSessionDto(
    val id: String,
    val name: String,
    @SerialName("runtime_label") val runtimeLabel: String,
    @SerialName("permission_mode") val permissionMode: String,
    val state: String,
    @SerialName("state_text") val stateText: String,
    @SerialName("last_error") val lastError: String? = null,
    val paused: List<AgentPausedDto> = emptyList(),
    @SerialName("working_since") val workingSince: String? = null
)

/** A thread with another agent that waits after too many replies. */
@Serializable
data class AgentPausedDto(val pair: String, @SerialName("peer_name") val peerName: String)

@Serializable
data class AgentTurnsDto(val items: List<AgentTurnDto>, @SerialName("next_cursor") val nextCursor: String? = null)

@Serializable
data class AgentTurnDto(
    val id: String,
    @SerialName("peer_name") val peerName: String,
    val attempt: Int,
    val outcome: String,
    val error: String? = null,
    @SerialName("started_at") val startedAt: String,
    @SerialName("ended_at") val endedAt: String? = null,
    val incoming: String? = null,
    val reply: String? = null
)

@Serializable
data class PairRequestDto(val pair: String)
