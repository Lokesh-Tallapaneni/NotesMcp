package app.notesmcp.android.data.remote.dto

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class AgentChatMemberDto(
    val prefix: String,
    val name: String,
    @SerialName("agent_id") val agentId: String? = null,
    val state: String? = null,
    @SerialName("state_text") val stateText: String? = null,
    val workdir: String? = null,
    @SerialName("waiting_for") val waitingFor: String? = null,
    @SerialName("state_since") val stateSince: String? = null,
    @SerialName("resume_at") val resumeAt: String? = null,
    val role: String? = null,
    val about: String? = null
)

@Serializable
data class AgentChatDto(
    val id: String,
    val kind: String,
    val title: String,
    val mode: String,
    val paused: Boolean,
    @SerialName("paused_by_you") val pausedByYou: Boolean = false,
    val archived: Boolean,
    val members: List<AgentChatMemberDto>,
    @SerialName("last_activity_at") val lastActivityAt: String? = null,
    val preview: String? = null,
    @SerialName("preview_author") val previewAuthor: String? = null,
    val waiting: Int,
    /** A message for you that you have not opened yet. */
    val unread: Boolean = false,
    @SerialName("unread_answer") val unreadAnswer: AgentUnreadAnswerDto? = null,
    /** A tool call here waits for your Allow or Deny. */
    val asking: AgentChatAskingDto? = null,
    /** Set on the conversation of a run. */
    val automation: AgentChatAutomationDto?
)

@Serializable
data class AgentChatAskingDto(val id: String, val author: String, val label: String, val at: String)

@Serializable
data class AgentUnreadAnswerDto(val id: String, val at: String, val author: String, val preview: String)

@Serializable
data class AgentChatListDto(
    val recent: List<AgentChatDto>,
    val older: List<AgentChatDto>,
    /** Archived chats, shown apart and restored by hand. */
    val archived: List<AgentChatDto> = emptyList(),
    /** Agents' messages waiting for you, oldest first, across chats. */
    val held: List<AgentHeldMessageDto> = emptyList(),
    /** False only on this phone, for a key that may not read chats: the Agents screen then has no chats section. */
    val allowed: Boolean = true
)

@Serializable
data class AgentHeldMessageDto(
    @SerialName("message_id") val messageId: String,
    @SerialName("chat_id") val chatId: String,
    @SerialName("chat_title") val chatTitle: String,
    val author: String,
    val to: String,
    val body: String,
    @SerialName("created_at") val createdAt: String,
    @SerialName("hop_limit") val hopLimit: Boolean = false
)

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
    val steps: Int,
    @SerialName("after_restart") val afterRestart: Boolean = false,
    val stopped: Boolean = false,
    @SerialName("took_s") val tookS: Long? = null,
    @SerialName("hop_limit") val hopLimit: Boolean = false,
    /** This post is what a run told its agent. */
    val run: AgentRunPageDto?
)

@Serializable
data class AgentChatStepDto(
    val id: String,
    val label: String,
    val outcome: String,
    val kind: String = "tool",
    val parent: String = ""
)

@Serializable
data class AgentChatStepsDto(val items: List<AgentChatStepDto>)

@Serializable
data class AgentChatAskDto(val id: String, val label: String, val detail: String)

@Serializable
data class AgentChatAskAnswerRequestDto(val allow: Boolean)

@Serializable
data class AgentChatSearchHitDto(
    @SerialName("chat_id") val chatId: String,
    @SerialName("chat_title") val chatTitle: String,
    val archived: Boolean = false,
    @SerialName("post_id") val postId: String,
    val author: String,
    @SerialName("created_at") val createdAt: String,
    val snippet: String
)

@Serializable
data class AgentChatSearchDto(val items: List<AgentChatSearchHitDto>)

@Serializable
data class AgentChatProgressDto(
    @SerialName("agent_id") val agentId: String,
    @SerialName("turn_id") val turnId: String,
    @SerialName("chat_id") val chatId: String,
    val text: String,
    val thinking: String,
    val steps: List<AgentChatStepDto>,
    @SerialName("more_steps") val moreSteps: Int,
    val part: Int,
    @SerialName("stable_lines") val stableLines: Int = 0,
    val asking: AgentChatAskDto? = null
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
    @SerialName("idempotency_key") val idempotencyKey: String,
    val mentions: List<String>? = null
)

@Serializable
data class AgentChatBodyRequestDto(val body: String)

@Serializable
data class AgentChatDeclineRequestDto(val reason: String? = null)

@Serializable
data class AgentChatIdsRequestDto(val ids: List<String>)

/** A change to one chat; only the fields set are sent (the client leaves nulls out). */
@Serializable
data class AgentChatUpdateRequestDto(
    val name: String? = null,
    val mode: String? = null,
    @SerialName("send_waiting") val sendWaiting: Boolean? = null,
    val archived: Boolean? = null,
    val paused: Boolean? = null
)
