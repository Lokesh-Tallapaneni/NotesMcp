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
data class PairRequestDto(val pair: String)

@Serializable
data class AgentChatMemberDto(
    val prefix: String,
    val name: String,
    @SerialName("agent_id") val agentId: String? = null,
    val state: String? = null,
    @SerialName("state_text") val stateText: String? = null
)

@Serializable
data class AgentChatDto(
    val id: String,
    val kind: String,
    val title: String,
    val mode: String,
    val paused: Boolean,
    val archived: Boolean,
    val members: List<AgentChatMemberDto>,
    @SerialName("last_activity_at") val lastActivityAt: String? = null,
    val preview: String? = null,
    @SerialName("preview_author") val previewAuthor: String? = null,
    val waiting: Int
)

@Serializable
data class AgentChatListDto(val recent: List<AgentChatDto>, val older: List<AgentChatDto>)

@Serializable
data class AgentChatRecipientDto(
    @SerialName("message_id") val messageId: String,
    val prefix: String,
    val name: String,
    val status: String,
    val reason: String? = null
)

@Serializable
data class AgentChatPostDto(
    val id: String,
    @SerialName("chat_id") val chatId: String,
    val author: String,
    @SerialName("author_prefix") val authorPrefix: String,
    val mine: Boolean,
    val body: String,
    @SerialName("created_at") val createdAt: String,
    @SerialName("reply_to") val replyTo: String? = null,
    val mentions: List<String>,
    @SerialName("mentions_all") val mentionsAll: Boolean,
    val held: String? = null,
    @SerialName("edited_by") val editedBy: String? = null,
    val notice: Boolean,
    val recipients: List<AgentChatRecipientDto>,
    val steps: Int
)

@Serializable
data class AgentChatStepDto(val id: String, val label: String, val outcome: String)

@Serializable
data class AgentChatStepsDto(val items: List<AgentChatStepDto>)

@Serializable
data class AgentChatProgressDto(
    @SerialName("agent_id") val agentId: String,
    @SerialName("turn_id") val turnId: String,
    @SerialName("chat_id") val chatId: String,
    val text: String,
    val thinking: String,
    val steps: List<AgentChatStepDto>,
    @SerialName("more_steps") val moreSteps: Int
)

@Serializable
data class AgentChatViewDto(
    val chat: AgentChatDto,
    val posts: List<AgentChatPostDto>,
    val queued: List<AgentChatPostDto>,
    val held: List<String>,
    val progress: List<AgentChatProgressDto>,
    @SerialName("next_cursor") val nextCursor: String? = null
)

@Serializable
data class AgentChatPostRequestDto(
    val body: String,
    @SerialName("reply_to") val replyTo: String? = null,
    @SerialName("idempotency_key") val idempotencyKey: String
)

@Serializable
data class AgentChatBodyRequestDto(val body: String)

@Serializable
data class AgentChatIdsRequestDto(val ids: List<String>)

@Serializable
data class AgentChatModeRequestDto(val mode: String, @SerialName("send_waiting") val sendWaiting: Boolean)
