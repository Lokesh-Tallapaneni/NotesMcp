package app.notesmcp.android.data.remote.dto

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/** CPU as a percent of one core (above 100 on several), memory in bytes, of a conversation's processes. */
@Serializable
data class AgentUsageDto(
    @SerialName("cpu_percent") val cpuPercent: Double,
    @SerialName("memory_bytes") val memoryBytes: Long
)

@Serializable
data class AgentConversationRowDto(
    val chat: AgentChatDto,
    /** Its name in the list: its own, "First conversation" or "New conversation". */
    val title: String,
    val running: Boolean,
    @SerialName("waiting_for_room") val waitingForRoom: Boolean,
    val usage: AgentUsageDto? = null
)

@Serializable
data class AgentRowDto(
    val agent: AgentChatMemberDto,
    @SerialName("runtime_label") val runtimeLabel: String,
    val conversations: Int,
    val running: Int,
    val waiting: Int,
    val unread: Boolean,
    @SerialName("last_activity_at") val lastActivityAt: String? = null,
    val preview: String? = null,
    @SerialName("can_remember") val canRemember: Boolean,
    val usage: AgentUsageDto? = null
)

@Serializable
data class AgentConversationLimitsDto(
    @SerialName("idle_minutes") val idleMinutes: Int,
    @SerialName("at_once") val atOnce: Int
)

@Serializable
data class AgentsViewDto(
    val agents: List<AgentRowDto>,
    val held: List<AgentHeldMessageDto>,
    val limits: AgentConversationLimitsDto,
    val usage: AgentUsageDto? = null,
    val others: List<AgentChatDto> = emptyList()
)

@Serializable
data class AgentPageDto(
    val agent: AgentRowDto,
    val conversations: List<AgentConversationRowDto>,
    val archived: List<AgentChatDto>,
    /** The conversation a remembering start copies, by its name; null when the agent has no saved session. */
    @SerialName("remember_from") val rememberFrom: String?
)

@Serializable
data class AgentGroupRowDto(
    val id: String,
    val name: String,
    val mode: String,
    val archived: Boolean,
    val members: List<AgentChatMemberDto>,
    val conversations: Int,
    val running: Int,
    val waiting: Int,
    val unread: Boolean,
    @SerialName("last_activity_at") val lastActivityAt: String? = null,
    val preview: String? = null,
    @SerialName("preview_author") val previewAuthor: String? = null,
    val remembers: List<String>
)

@Serializable
data class AgentGroupsViewDto(val groups: List<AgentGroupRowDto>, val archived: List<AgentGroupRowDto>)

@Serializable
data class AgentGroupPageDto(
    val group: AgentGroupRowDto,
    val conversations: List<AgentConversationRowDto>,
    val archived: List<AgentChatDto>
)

@Serializable
data class AgentNewConversationDto(val chat: AgentChatDto, val fresh: List<String>)

@Serializable
data class AgentNewConversationRequestDto(val title: String? = null, val start: String)

@Serializable
data class AgentGroupCreateRequestDto(val name: String, val members: List<String>, val mode: String)

/** A new group and its first conversation; the app opens the conversation. */
@Serializable
data class AgentGroupCreatedDto(val chat: AgentChatDto)

/** A change to a group; only the fields set are sent. */
@Serializable
data class AgentGroupUpdateRequestDto(val archived: Boolean? = null)

@Serializable
data class AgentUsageConversationDto(
    val chat: String,
    @SerialName("cpu_percent") val cpuPercent: Double,
    @SerialName("memory_bytes") val memoryBytes: Long
)

@Serializable
data class AgentUsageAgentDto(
    val agent: String,
    @SerialName("cpu_percent") val cpuPercent: Double,
    @SerialName("memory_bytes") val memoryBytes: Long,
    val conversations: List<AgentUsageConversationDto>
)

/** The `agent_usage` live event: every agent with a conversation running, read every two seconds. */
@Serializable
data class AgentUsageEventDto(val agents: List<AgentUsageAgentDto>)

/** The agent list's answer, read only for what New agent offers. */
@Serializable
data class AgentSessionsFormDto(
    val runtimes: List<AgentRuntimeDto>,
    /** Whether this caller may give an agent full access (only on the server's computer). */
    @SerialName("full_here") val fullHere: Boolean,
    /** The folders agents already work in, the most recently changed first. */
    val workdirs: List<String>,
    @SerialName("workdir_example") val workdirExample: String
)

@Serializable
data class AgentRuntimeDto(
    val runtime: String,
    val label: String,
    val available: Boolean,
    val reason: String? = null,
    val modes: List<String> = emptyList()
)

@Serializable
data class AgentSessionCreateRequestDto(
    val name: String,
    val runtime: String,
    val workdir: String,
    @SerialName("permission_mode") val permissionMode: String,
    val model: String? = null,
    val role: String? = null
)

/** What the server answers for a new agent; the phone reads its id and name. */
@Serializable
data class AgentSessionCreatedDto(val id: String, val name: String)
