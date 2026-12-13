package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.AgentMainAction
import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import java.time.Duration
import java.time.Instant
import kotlinx.coroutines.delay

private const val TICK_MS = 1_000L
private const val MARK_STROKE = 0.14f
private const val MARK_RADIUS = 0.36f
private const val MARK_DASH = 0.18f
private const val HALF_TURN = 180f
private const val CROSS_REACH = 0.7f

private fun dashed(length: Float) = PathEffect.dashPathEffect(floatArrayOf(length, length))

/** Seconds since [start], counted every second; null when there is no start. */
@Composable
internal fun secondsSince(start: Instant?): Long? {
    var now by remember(start) { mutableStateOf(Instant.now()) }
    LaunchedEffect(start) {
        // Cancelled with the row or a new start, which ends the loop at its next delay.
        while (start != null) {
            delay(TICK_MS)
            now = Instant.now()
        }
    }
    return start?.let { Duration.between(it, now).seconds }
}

/** A secondary line inside an already padded row or column (MutedText brings its own side padding). */
@Composable
internal fun RowDetail(text: String, maxLines: Int = Int.MAX_VALUE) {
    AppText(text, style = AppTheme.type.secondary, color = AppTheme.colors.ink3, maxLines = maxLines)
}

/** The state as a shape as well as a colour (the row's words say it too): filled, half, ring, dashed ring, cross. */
@Composable
internal fun AgentStateMark(state: AgentState, modifier: Modifier = Modifier) {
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

/** The one button an agent in [state] offers, as on the web: start a stopped one, restart a failed one, else stop. */
internal fun mainActionFor(state: AgentState?): AgentMainAction = when (state) {
    AgentState.STOPPED, AgentState.UNKNOWN, null -> AgentMainAction.START
    AgentState.FAILED -> AgentMainAction.RESTART
    AgentState.STARTING, AgentState.IDLE, AgentState.WORKING -> AgentMainAction.STOP
}

internal fun AgentMainAction.label(): Int = when (this) {
    AgentMainAction.START -> R.string.agents_start
    AgentMainAction.STOP -> R.string.agents_stop
    AgentMainAction.RESTART -> R.string.agents_restart
    AgentMainAction.STOP_ANSWER -> R.string.agents_chat_stop_answer
}
