package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.dto.AgentSessionDto
import app.notesmcp.android.data.remote.dto.AgentSessionsDto
import app.notesmcp.android.data.remote.dto.AgentTurnDto
import app.notesmcp.android.domain.model.AgentPermission
import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.AgentTurn
import app.notesmcp.android.domain.model.PausedPair
import app.notesmcp.android.domain.model.RunningAgent
import app.notesmcp.android.domain.model.RunningAgents
import app.notesmcp.android.domain.model.TurnOutcome
import java.time.Instant
import java.time.OffsetDateTime

fun AgentSessionsDto.toRunningAgents() = RunningAgents(items.map { it.toAgent() }, canManage, pairLimit)

fun AgentSessionDto.toAgent(): RunningAgent {
    val agentState = stateOf(state)
    return RunningAgent(
        id = id,
        name = name,
        runtimeLabel = runtimeLabel,
        state = agentState,
        stateText = stateText,
        lastError = lastError?.trim()?.ifBlank { null },
        permission = permissionOf(permissionMode),
        workingSince = workingSince?.takeIf { agentState == AgentState.WORKING }?.let(::instantOf),
        paused = paused.map { PausedPair(it.pair, name, it.peerName) }
    )
}

fun AgentTurnDto.toTurn() = AgentTurn(
    id = id,
    peerName = peerName,
    attempt = attempt,
    outcome = outcomeOf(outcome),
    error = error?.trim()?.ifBlank { null },
    startedAt = instantOf(startedAt),
    endedAt = endedAt?.let(::instantOf),
    incoming = incoming,
    reply = reply
)

private fun instantOf(iso: String): Instant = OffsetDateTime.parse(iso).toInstant()

private fun stateOf(value: String) = when (value) {
    "starting" -> AgentState.STARTING
    "idle" -> AgentState.IDLE
    "working" -> AgentState.WORKING
    "stopped" -> AgentState.STOPPED
    "failed" -> AgentState.FAILED
    else -> AgentState.UNKNOWN
}

private fun permissionOf(value: String) = when (value) {
    "read-only" -> AgentPermission.READ_ONLY
    "edit" -> AgentPermission.EDIT
    "full" -> AgentPermission.FULL
    else -> AgentPermission.UNKNOWN
}

private fun outcomeOf(value: String) = when (value) {
    "done" -> TurnOutcome.DONE
    "timed_out" -> TurnOutcome.TIMED_OUT
    "failed" -> TurnOutcome.FAILED
    else -> TurnOutcome.WORKING
}
