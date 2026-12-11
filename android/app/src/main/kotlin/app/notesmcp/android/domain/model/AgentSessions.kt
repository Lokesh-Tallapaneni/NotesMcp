package app.notesmcp.android.domain.model

import java.time.Instant

/** What a managed agent is doing; [UNKNOWN] is a state this app does not know yet (the row still shows its words). */
enum class AgentState { STARTING, IDLE, WORKING, STOPPED, FAILED, UNKNOWN }

/** What a managed agent may do in its working folder. */
enum class AgentPermission { READ_ONLY, EDIT, FULL, UNKNOWN }

/** The one button a row offers, chosen by its state as on the web. */
enum class AgentMainAction { START, STOP, RESTART }

/** A thread between [agentName] and [peerName] that waits after too many replies. */
data class PausedPair(val pair: String, val agentName: String, val peerName: String)

data class RunningAgent(
    val id: String,
    val name: String,
    val runtimeLabel: String,
    val state: AgentState,
    val stateText: String,
    val lastError: String?,
    val permission: AgentPermission,
    /** When the turn it is answering began; set only while [state] is [AgentState.WORKING]. */
    val workingSince: Instant?,
    val paused: List<PausedPair>
) {
    val mainAction: AgentMainAction
        get() = when (state) {
            AgentState.STOPPED -> AgentMainAction.START
            AgentState.FAILED -> AgentMainAction.RESTART
            else -> AgentMainAction.STOP
        }
}

/** The agents NotesMCP runs, whether this device may create them, and after how many replies a pair pauses. */
data class RunningAgents(val agents: List<RunningAgent>, val canManage: Boolean, val pairLimit: Int) {
    /** Each paused pair once, though both of its agents list it. */
    val pausedPairs: List<PausedPair>
        get() = agents.flatMap { it.paused }.distinctBy { it.pair }
}

/** How a turn ended; [WORKING] is a turn still being answered. */
enum class TurnOutcome { DONE, TIMED_OUT, FAILED, WORKING }

/** One message an agent was asked to answer, and its reply. */
data class AgentTurn(
    val id: String,
    val peerName: String,
    /** 1 for the first try; a turn retried after a hang counts up. */
    val attempt: Int,
    val outcome: TurnOutcome,
    val error: String?,
    val startedAt: Instant,
    val endedAt: Instant?,
    val incoming: String?,
    val reply: String?
)
