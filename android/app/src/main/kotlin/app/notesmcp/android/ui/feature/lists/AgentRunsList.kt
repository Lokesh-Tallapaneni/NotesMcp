package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.withStyle
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.model.AgentRun
import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.OngoingRuns
import app.notesmcp.android.domain.model.RunGroup
import app.notesmcp.android.domain.model.RunStatus
import app.notesmcp.android.domain.model.RunsView
import app.notesmcp.android.ui.common.ErrorState
import app.notesmcp.android.ui.common.LoadMoreRow
import app.notesmcp.android.ui.common.LoadingRows
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.designsystem.components.AppRichText
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.asHeading
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.designsystem.tokens.rowMotion
import java.time.Instant

/** What the Runs list opens and reads. A run that started is its conversation; one that did not has its own page. */
class RunListActions(
    val onOpenChat: (String) -> Unit,
    val onOpenRun: (String) -> Unit,
    /** What one automation did. */
    val onOpenAutomation: (String) -> Unit,
    /** Lists the earlier runs of one automation too. */
    val onEarlier: suspend (String) -> AppResult<Unit>
) {
    fun open(run: AgentRun) = run.chatId?.let(onOpenChat) ?: onOpenRun(run.id)
}

/** The runs grouped by automation: those that wait for you, the one ongoing chat, then the rest. */
internal fun LazyListScope.runList(state: ResourceState<RunsView>, actions: RunListActions, onRetry: () -> Unit) {
    when (state) {
        ResourceState.Loading -> item(key = "runs-loading") { LoadingRows(rows = LOADING_RUNS) }
        is ResourceState.Error -> item(key = "runs-error") { ErrorState(state.error, onRetry) }
        is ResourceState.Content -> {
            if (state.value.groups.isEmpty()) {
                item(key = "runs-none") { MutedText(stringResource(R.string.agents_runs_none)) }
            }
            state.value.groups.forEach { runGroup(it, actions) }
        }
    }
}

private fun LazyListScope.runGroup(group: RunGroup, actions: RunListActions) {
    item(key = "run-group:${group.automationId}", contentType = "run-group") {
        GroupHeading(group) { actions.onOpenAutomation(group.automationId) }
    }
    val (waiting, rest) = group.runs.partition { it.chatId == null && it.status == RunStatus.WAITING }
    runRows(waiting, actions)
    group.ongoing?.let { one ->
        item(key = "run-ongoing:${group.automationId}", contentType = "run") {
            OngoingRow(one, rowMotion()) { actions.onOpenChat(one.chatId) }
        }
    }
    runRows(rest, actions)
    if (group.more > 0) {
        item(key = "run-more:${group.automationId}", contentType = "run-more") {
            LoadMoreRow(
                group.more,
                label = pluralStringResource(R.plurals.agents_runs_earlier, group.more, group.more)
            ) { actions.onEarlier(group.automationId) }
        }
    }
}

private fun LazyListScope.runRows(runs: List<AgentRun>, actions: RunListActions) =
    items(runs, key = { "run:${it.id}" }, contentType = { "run" }) { run ->
        RunRow(run, rowMotion()) { actions.open(run) }
    }

/** While searching: the runs whose title or automation matches [query], under a count; answers how many. */
internal fun LazyListScope.runMatches(view: RunsView, query: String, actions: RunListActions): Int {
    val found = view.groups.flatMap { group -> group.runs.filter { nameMatches(query, it.title, group.name) } }
    if (found.isEmpty()) return 0
    item(key = "match-runs") { MatchLabel(stringResource(R.string.agents_tab_runs), found.size) }
    items(found, key = { "match-run:${it.id}" }, contentType = { "run" }) { run -> RunRow(run) { actions.open(run) } }
    return found.size
}

/** The automation's name over its runs, opening what it did; at the right whether it is off and this week's runs. */
@Composable
private fun GroupHeading(group: RunGroup, onOpen: () -> Unit) {
    Row(
        Modifier.fillMaxWidth()
            .heightIn(min = Sizes.touchTarget)
            .clickable(role = Role.Button, onClick = onOpen)
            .padding(start = Spacing.lg, end = Spacing.lg, top = Spacing.md, bottom = Spacing.xs),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
        verticalAlignment = Alignment.Bottom
    ) {
        AppText(group.name, Modifier.weight(1f).asHeading(), style = AppTheme.type.bodyStrong, maxLines = 1)
        val week = group.runsThisWeek
        val line = listOfNotNull(
            stringResource(R.string.agents_runs_off).takeUnless { group.enabled },
            if (week > 0) pluralStringResource(R.plurals.agents_runs_week, week, week) else null
        ).joinToString(" · ")
        if (line.isNotEmpty()) RowDetail(line, maxLines = 1)
    }
}

@Composable
private fun RunRow(run: AgentRun, modifier: Modifier = Modifier, onOpen: () -> Unit) = StatusRow(
    run.title,
    RunLine(run.status, run.statusText, run.asking != null, run.at, run.agentName),
    modifier,
    onOpen
)

@Composable
private fun OngoingRow(one: OngoingRuns, modifier: Modifier, onOpen: () -> Unit) = StatusRow(
    stringResource(R.string.agents_runs_ongoing),
    RunLine(one.status, one.statusText, one.asking != null, one.at, agentName = null),
    modifier,
    onOpen
)

private class RunLine(
    val status: RunStatus,
    val text: String,
    val asks: Boolean,
    val at: Instant,
    val agentName: String?
)

/** What needs you comes first and in its colour, then the agent; anything else is the run's state in words. */
@Composable
private fun StatusRow(title: String, line: RunLine, modifier: Modifier, onOpen: () -> Unit) {
    val need = when {
        line.status == RunStatus.WAITING -> line.text
        line.asks -> stringResource(R.string.agents_chat_asks_you)
        else -> null
    }
    val rest = if (need == null) line.text else line.agentName
    val time = postTime(line.at)
    ChatListRow(
        title,
        unread = false,
        spoken = listOfNotNull(title, need, rest, time).joinToString(". "),
        modifier = modifier,
        onOpen = onOpen,
        lead = { RunMark(line.status) },
        end = { RowDetail(time) }
    ) {
        AppRichText(
            buildAnnotatedString {
                need?.let { withStyle(SpanStyle(color = AppTheme.colors.wait)) { append(it) } }
                rest?.let { append(if (need == null) it else " · $it") }
            },
            style = AppTheme.type.secondary,
            color = AppTheme.colors.ink3
        )
    }
}

/** A run's state as a shape as well as a colour: a dot waits, a tick is done, a dash skipped, else an agent's mark. */
@Composable
internal fun RunMark(status: RunStatus) {
    val colors = AppTheme.colors
    when (status) {
        RunStatus.QUEUED -> AgentStateMark(AgentState.STARTING)
        RunStatus.WORKING -> AgentStateMark(AgentState.WORKING)
        RunStatus.FAILED -> AgentStateMark(AgentState.FAILED)
        RunStatus.UNKNOWN -> AgentStateMark(AgentState.UNKNOWN)
        RunStatus.WAITING -> Canvas(Modifier.size(Sizes.statusIcon)) {
            drawCircle(colors.wait, size.minDimension * DOT_SHARE)
        }
        RunStatus.DONE -> Canvas(Modifier.size(Sizes.statusIcon)) {
            val stroke = size.minDimension * STROKE_SHARE
            val turn = Offset(size.width * TICK_TURN_X, size.height * TICK_TURN_Y)
            val start = Offset(size.width * TICK_START_X, size.height * TICK_START_Y)
            val end = Offset(size.width * TICK_END_X, size.height * TICK_END_Y)
            drawLine(colors.positive, start, turn, stroke, StrokeCap.Round)
            drawLine(colors.positive, turn, end, stroke, StrokeCap.Round)
        }
        RunStatus.SKIPPED -> Canvas(Modifier.size(Sizes.statusIcon)) {
            val half = Offset(size.width * DASH_HALF, 0f)
            drawLine(colors.ink3, center - half, center + half, size.minDimension * STROKE_SHARE, StrokeCap.Round)
        }
    }
}

private const val LOADING_RUNS = 3
private const val DOT_SHARE = 0.3f
private const val STROKE_SHARE = 0.12f
private const val DASH_HALF = 0.25f
private const val TICK_START_X = 0.2f
private const val TICK_START_Y = 0.52f
private const val TICK_TURN_X = 0.42f
private const val TICK_TURN_Y = 0.74f
private const val TICK_END_X = 0.82f
private const val TICK_END_Y = 0.28f
