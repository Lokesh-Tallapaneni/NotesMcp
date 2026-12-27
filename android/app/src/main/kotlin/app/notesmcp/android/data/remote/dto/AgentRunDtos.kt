package app.notesmcp.android.data.remote.dto

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class AgentRunDto(
    val id: String,
    @SerialName("automation_id") val automationId: String,
    val title: String,
    val status: String,
    @SerialName("status_text") val statusText: String,
    @SerialName("agent_name") val agentName: String,
    @SerialName("item_id") val itemId: String?,
    @SerialName("record_id") val recordId: String?,
    @SerialName("chat_id") val chatId: String?,
    val changes: Int,
    val asking: AgentChatAskingDto?,
    val at: String
)

@Serializable
data class AgentRunOngoingDto(
    @SerialName("chat_id") val chatId: String,
    val status: String,
    @SerialName("status_text") val statusText: String,
    val asking: AgentChatAskingDto?,
    val at: String
)

@Serializable
data class AgentRunGroupDto(
    @SerialName("automation_id") val automationId: String,
    val name: String,
    val enabled: Boolean,
    val waiting: Int,
    @SerialName("runs_this_week") val runsThisWeek: Int,
    val ongoing: AgentRunOngoingDto?,
    val runs: List<AgentRunDto>,
    val more: Int
)

@Serializable
data class AgentRunsViewDto(val groups: List<AgentRunGroupDto>, val waiting: Int)

@Serializable
data class AgentRunPageDto(
    val run: AgentRunDto,
    @SerialName("automation_name") val automationName: String,
    val prompt: String,
    val about: String,
    @SerialName("queued_at") val queuedAt: String,
    @SerialName("expires_at") val expiresAt: String?
)

@Serializable
data class AutomationDayDto(val date: String, val ran: Int, val skipped: Int)

@Serializable
data class AutomationDidDto(val label: String, val count: Int)

@Serializable
data class AutomationOverviewDto(
    @SerialName("automation_id") val automationId: String,
    val name: String,
    val enabled: Boolean,
    @SerialName("agent_name") val agentName: String,
    val start: String?,
    val waiting: Int,
    val ran: Int,
    val skipped: Int,
    @SerialName("not_started") val notStarted: Int,
    @SerialName("usual_seconds") val usualSeconds: Long?,
    val days: List<AutomationDayDto>,
    val did: List<AutomationDidDto>,
    val changes: Int,
    @SerialName("open_run") val openRun: AgentRunDto?
)

/** The automation a run's conversation belongs to. */
@Serializable
data class AgentChatAutomationDto(val id: String, val name: String)
