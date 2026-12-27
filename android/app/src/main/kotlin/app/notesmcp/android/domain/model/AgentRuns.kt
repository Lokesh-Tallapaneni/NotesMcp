package app.notesmcp.android.domain.model

import java.time.Instant
import java.time.LocalDate

/** Where a run of an automation that asks an agent stands. */
enum class RunStatus { WAITING, QUEUED, WORKING, DONE, SKIPPED, FAILED, UNKNOWN }

/** One run: what started it ([title]), how it stands in the server's words, and its conversation once it started. */
data class AgentRun(
    val id: String,
    val automationId: String,
    val title: String,
    val status: RunStatus,
    val statusText: String,
    val agentName: String,
    val itemId: String?,
    val recordId: String?,
    val chatId: String?,
    /** What its agent changed, which can be undone in Review. */
    val changes: Int,
    /** What its agent asks to do and waits for, while it works. */
    val asking: ChatAsking?,
    val at: Instant
)

/** The runs of an automation that keeps one conversation, listed as that one conversation. */
data class OngoingRuns(
    val chatId: String,
    val status: RunStatus,
    val statusText: String,
    val asking: ChatAsking?,
    val at: Instant
)

/** One automation's runs, those that wait for you first; [more] ended ones are not listed. */
data class RunGroup(
    val automationId: String,
    val name: String,
    val enabled: Boolean,
    val waiting: Int,
    val runsThisWeek: Int,
    val ongoing: OngoingRuns?,
    val runs: List<AgentRun>,
    val more: Int
)

data class RunsView(val groups: List<RunGroup>, val waiting: Int)

/** A run with what its agent is or was told: the [prompt], then [about] its item or record. */
data class RunPage(
    val run: AgentRun,
    val automationName: String,
    val prompt: String,
    val about: String,
    val queuedAt: Instant,
    /** When a run that waits for you is skipped. */
    val expiresAt: Instant?
)

data class RunDay(val date: LocalDate, val ran: Int, val skipped: Int)

/** What the agent did, counted by kind: "Completed" 4. */
data class RunDid(val label: String, val count: Int)

/** What one automation did over the last 14 days. */
data class AutomationOverview(
    val automationId: String,
    val name: String,
    val enabled: Boolean,
    val agentName: String,
    /** You approve each run, or it starts by itself; null when the automation no longer asks an agent. */
    val asksFirst: Boolean?,
    val waiting: Int,
    val ran: Int,
    val skipped: Int,
    /** Runs that failed before their agent was told. */
    val notStarted: Int,
    val usualSeconds: Long?,
    val days: List<RunDay>,
    val did: List<RunDid>,
    val changes: Int,
    /** Where Open goes: the run that waits longest, else the newest. */
    val openRun: AgentRun?
)
