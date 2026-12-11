package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import app.notesmcp.android.R
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.format.elapsedText
import app.notesmcp.android.domain.model.AgentMainAction
import app.notesmcp.android.domain.model.AgentPermission
import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.PausedPair
import app.notesmcp.android.domain.model.RunningAgent
import app.notesmcp.android.domain.model.RunningAgents
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.feature.projects.CatalogEvent
import app.notesmcp.android.ui.feature.projects.CatalogUiState
import java.time.Duration
import java.time.Instant
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive

private const val TICK_MS = 1_000L
private const val MARK_STROKE = 0.14f
private const val MARK_RADIUS = 0.36f
private const val MARK_DASH = 0.18f
private const val HALF_TURN = 180f
private const val CROSS_REACH = 0.7f

private fun dashed(length: Float) = PathEffect.dashPathEffect(floatArrayOf(length, length))

/** The agents NotesMCP runs, first on the Agents screen; nothing is drawn when there are none. */
internal fun LazyListScope.runningAgents(
    running: RunningAgents,
    catalogState: CatalogUiState,
    onCatalog: (CatalogEvent) -> Unit,
    onOpenTurns: (RunningAgent) -> Unit
) {
    if (running.agents.isEmpty()) return
    item(key = "running-title") {
        SectionHeader(stringResource(R.string.agents_running), count = running.agents.size.toString())
        MutedText(stringResource(R.string.agents_running_create_here))
    }
    val paused = running.pausedPairs
    items(paused.size, key = { "paused:${paused[it].pair}" }, contentType = { "paused" }) { index ->
        PausedRow(paused[index], running.pairLimit, catalogState, onCatalog)
    }
    items(running.agents.size, key = { "agent:${running.agents[it].id}" }, contentType = { "agent" }) { index ->
        AgentRow(running.agents[index], catalogState, onCatalog, onOpenTurns)
    }
}

@Composable
private fun AgentRow(
    agent: RunningAgent,
    state: CatalogUiState,
    onCatalog: (CatalogEvent) -> Unit,
    onOpenTurns: (RunningAgent) -> Unit
) {
    Row(
        Modifier.fillMaxWidth()
            .heightIn(min = Sizes.listRow)
            .clickable(onClickLabel = stringResource(R.string.agents_turns)) { onOpenTurns(agent) }
            .padding(horizontal = Spacing.lg, vertical = Spacing.sm),
        horizontalArrangement = Arrangement.spacedBy(Spacing.md),
        verticalAlignment = Alignment.CenterVertically
    ) {
        AgentStateMark(agent.state)
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(Spacing.xxs)) {
            AppText(agent.name, style = AppTheme.type.bodyStrong)
            RowDetail(agentLine(agent))
        }
        val label = stringResource(agent.mainAction.label())
        val spoken = stringResource(R.string.agents_action_for, label, agent.name)
        Guarded(state.adminAvailable, { onCatalog(CatalogEvent.TappedAdminOnly) }) {
            AppButton(
                label = label,
                onClick = {
                    onCatalog(CatalogEvent.Run(CatalogAction.RunAgent(agent.id, agent.name, agent.mainAction)))
                },
                modifier = Modifier.semantics { contentDescription = spoken },
                enabled = state.adminAvailable
            )
        }
    }
}

/** "Claude Code · Answering a message 0:03 · Can edit files", as the web's row says it. */
@Composable
private fun agentLine(agent: RunningAgent): String {
    val since = secondsSince(agent.workingSince)
    val stateWords = when {
        since != null -> "${agent.stateText} ${elapsedText(since)}"
        agent.state == AgentState.FAILED && agent.lastError != null -> "${agent.stateText}: ${agent.lastError}"
        else -> agent.stateText
    }
    val mode = agent.permission.label()?.let { stringResource(it) }
    return listOfNotNull(agent.runtimeLabel, stateWords, mode).joinToString(" · ")
}

/** Seconds since [start], counted every second; null when there is no start. */
@Composable
private fun secondsSince(start: Instant?): Long? {
    val now by produceState(Instant.now(), start) {
        while (start != null && isActive) {
            delay(TICK_MS)
            value = Instant.now()
        }
    }
    return start?.let { Duration.between(it, now).seconds }
}

@Composable
private fun PausedRow(pair: PausedPair, limit: Int, state: CatalogUiState, onCatalog: (CatalogEvent) -> Unit) {
    val names = "${pair.agentName} ↔ ${pair.peerName}"
    Row(
        Modifier.fillMaxWidth()
            .background(AppTheme.colors.waitSoft)
            .padding(horizontal = Spacing.lg, vertical = Spacing.sm),
        horizontalArrangement = Arrangement.spacedBy(Spacing.md),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(Spacing.xxs)) {
            AppText(
                stringResource(R.string.agents_paused, pair.agentName, pair.peerName, limit),
                style = AppTheme.type.bodyStrong
            )
            RowDetail(stringResource(R.string.agents_paused_note))
        }
        Guarded(state.adminAvailable, { onCatalog(CatalogEvent.TappedAdminOnly) }) {
            AppButton(
                label = stringResource(R.string.agents_resume),
                onClick = { onCatalog(CatalogEvent.Run(CatalogAction.ResumePair(pair.pair, names))) },
                enabled = state.adminAvailable
            )
        }
    }
}

/** A secondary line inside an already padded row or column (MutedText brings its own side padding). */
@Composable
internal fun RowDetail(text: String) {
    AppText(text, style = AppTheme.type.secondary, color = AppTheme.colors.ink3)
}

/** The state as a shape as well as a colour (the row's words say it too): filled, half, ring, dashed ring, cross. */
@Composable
private fun AgentStateMark(state: AgentState, modifier: Modifier = Modifier) {
    val colors = AppTheme.colors
    Canvas(modifier.size(Sizes.statusIcon)) {
        val stroke = size.minDimension * MARK_STROKE
        val radius = size.minDimension * MARK_RADIUS
        when (state) {
            AgentState.IDLE -> drawCircle(colors.positive, radius)
            AgentState.WORKING -> {
                drawCircle(colors.accent, radius, style = Stroke(stroke))
                drawArc(colors.accent, -HALF_TURN / 2, HALF_TURN, useCenter = true)
            }
            AgentState.STARTING -> {
                val dash = radius * MARK_DASH * 2
                drawCircle(colors.ink3, radius, style = Stroke(stroke, pathEffect = dashed(dash)))
            }
            AgentState.FAILED -> {
                val a = center - Offset(radius, radius) * CROSS_REACH
                val b = center + Offset(radius, radius) * CROSS_REACH
                drawLine(colors.signal, a, b, stroke)
                drawLine(colors.signal, Offset(a.x, b.y), Offset(b.x, a.y), stroke)
            }
            AgentState.STOPPED, AgentState.UNKNOWN -> drawCircle(colors.ink3, radius, style = Stroke(stroke))
        }
    }
}

private fun AgentMainAction.label(): Int = when (this) {
    AgentMainAction.START -> R.string.agents_start
    AgentMainAction.STOP -> R.string.agents_stop
    AgentMainAction.RESTART -> R.string.agents_restart
}

private fun AgentPermission.label(): Int? = when (this) {
    AgentPermission.READ_ONLY -> R.string.agents_mode_read_only
    AgentPermission.EDIT -> R.string.agents_mode_edit
    AgentPermission.FULL -> R.string.agents_mode_full
    AgentPermission.UNKNOWN -> null
}
