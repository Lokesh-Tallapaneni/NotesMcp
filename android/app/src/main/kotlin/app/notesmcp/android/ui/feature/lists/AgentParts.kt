package app.notesmcp.android.ui.feature.lists

import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.format.elapsedText
import app.notesmcp.android.domain.model.AgentMainAction
import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.ChatMember
import app.notesmcp.android.ui.common.LocalAppClock
import app.notesmcp.android.ui.common.clockFormat
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Motion
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import java.time.Duration
import java.time.Instant
import java.time.ZoneId
import kotlinx.coroutines.delay

private const val TICK_MS = 1_000L
private const val MARK_STROKE = 0.14f
private const val MARK_RADIUS = 0.36f
private const val MARK_DASH = 0.18f
private const val HALF_TURN = 180f
private const val CROSS_REACH = 0.7f

// A working mark breathes between full and this opacity, as the web's busy-pulse.
private const val PULSE_LOW = 0.55f

private fun dashed(length: Float) = PathEffect.dashPathEffect(floatArrayOf(length, length))

/** Seconds since [start], counted every second; null when there is no start. */
@Composable
internal fun secondsSince(start: Instant?): Long? {
    val clock = LocalAppClock.current
    var now by remember(start) { mutableStateOf(clock.now()) }
    LaunchedEffect(start) {
        // Cancelled with the row or a new start, which ends the loop at its next delay.
        while (start != null) {
            delay(TICK_MS)
            now = clock.now()
        }
    }
    return start?.let { Duration.between(it, now).seconds }
}

/** A secondary line inside an already padded row or column (MutedText brings its own side padding). */
@Composable
internal fun RowDetail(text: String, maxLines: Int = Int.MAX_VALUE) {
    AppText(text, style = AppTheme.type.secondary, color = AppTheme.colors.ink3, maxLines = maxLines)
}

/**
 * The state as a shape as well as a colour (the row's words say it too): filled, half, ring, dashed ring, cross. A
 * working mark pulses, so an answer in progress shows at a glance; still when the system asks for reduced motion.
 */
@Composable
internal fun AgentStateMark(state: AgentState, modifier: Modifier = Modifier) {
    val colors = AppTheme.colors
    val pulse = if (state == AgentState.WORKING && !AppTheme.reduceMotion) {
        rememberInfiniteTransition(label = "working").animateFloat(
            initialValue = 1f,
            targetValue = PULSE_LOW,
            animationSpec = infiniteRepeatable(
                tween(Motion.SHIMMER_LOOP / 2, easing = Motion.easing),
                RepeatMode.Reverse
            ),
            label = "workingAlpha"
        ).value
    } else {
        1f
    }
    Canvas(modifier.size(Sizes.statusIcon).alpha(pulse)) {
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
            AgentState.LIMITED -> drawCircle(colors.signal, radius, style = Stroke(stroke, pathEffect = dashed(radius)))
            AgentState.STOPPED, AgentState.REMOVED, AgentState.UNKNOWN -> drawCircle(
                colors.ink3,
                radius,
                style = Stroke(stroke)
            )
        }
    }
}

/** The one button an agent in [state] offers, as on the web: start a stopped one, restart a failed one, else stop. */
internal fun mainActionFor(state: AgentState?): AgentMainAction = when (state) {
    AgentState.STOPPED, AgentState.REMOVED, AgentState.UNKNOWN, null -> AgentMainAction.START
    AgentState.FAILED -> AgentMainAction.RESTART
    AgentState.STARTING, AgentState.IDLE, AgentState.WORKING, AgentState.LIMITED -> AgentMainAction.STOP
}

/**
 * What a direct chat's More sheet offers for its agent: the main action, and Restart beside Stop for a running one.
 * A stopped or failed agent's main action already starts it, so Restart is not listed twice.
 */
internal fun moreActionsFor(state: AgentState?): List<AgentMainAction> = mainActionFor(state).let { main ->
    if (main == AgentMainAction.STOP) listOf(main, AgentMainAction.RESTART) else listOf(main)
}

// A start usually takes seconds; past this the words say it is slow, as on the web.
private const val SLOW_START_S = 30L

/** A member's state in words as on the web: how long a start has taken, and until when a usage limit lasts. */
@Composable
internal fun memberState(member: ChatMember): String? {
    val text = member.stateText ?: return null
    val since = member.stateSince.takeIf { member.state == AgentState.STARTING }
    val resume = member.resumeAt.takeIf { member.state == AgentState.LIMITED }
    return when {
        since != null -> {
            val seconds = secondsSince(since) ?: 0
            val time = elapsedText(seconds)
            stringResource(
                if (seconds >=
                    SLOW_START_S
                ) {
                    R.string.agents_state_slow
                } else {
                    R.string.agents_state_for
                },
                text,
                time
            )
        }
        resume != null -> {
            val at = clockFormat().format(resume.atZone(ZoneId.systemDefault()))
            stringResource(R.string.agents_state_until, text, at)
        }
        else -> text
    }
}

internal fun AgentMainAction.label(): Int = when (this) {
    AgentMainAction.START -> R.string.agents_start
    AgentMainAction.STOP -> R.string.agents_stop
    AgentMainAction.RESTART -> R.string.agents_restart
    AgentMainAction.STOP_ANSWER -> R.string.agents_chat_stop_answer
}

/** How long the agent lists wait after a live event before reading again, so a burst is one read. */
internal const val LIVE_SETTLE_MS = 300L
