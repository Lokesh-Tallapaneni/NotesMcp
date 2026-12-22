package app.notesmcp.android.ui.designsystem.icons

import androidx.annotation.StringRes
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.Dp
import app.notesmcp.android.R
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes

/** The state of a task or item. Shape first, colour second: every state also has words (its label). */
enum class ItemStatus(@StringRes val label: Int) {
    OPEN(R.string.status_open),
    WAITING(R.string.status_waiting),
    OVERDUE(R.string.status_overdue),
    DONE(R.string.status_done),
    PLACEHOLDER(R.string.status_placeholder),
    NOTE(R.string.status_note)
}

private const val GRID = 18f
private const val RING_RADIUS = 6.5f
private const val RING_STROKE = 1.6f
private const val MARK_STROKE = 1.8f
private val DASH = floatArrayOf(2.5f, 2.5f)

/**
 * Status glyph drawn on a canvas so two parts can have two colours (a tinted VectorDrawable cannot).
 * [markColor] is the cut-out mark inside filled shapes; it is the surface colour so it keeps contrast in dark mode.
 */
@Composable
fun StatusIcon(
    status: ItemStatus,
    modifier: Modifier = Modifier,
    size: Dp = Sizes.statusIcon,
    /** What a screen reader says: the item status, another meaning (a connect step), or null for decoration. */
    description: String? = stringResource(status.label)
) {
    val colors = AppTheme.colors
    val color = when (status) {
        ItemStatus.OPEN -> colors.ink3
        ItemStatus.WAITING -> colors.wait
        ItemStatus.OVERDUE -> colors.signal
        ItemStatus.DONE -> colors.positive
        ItemStatus.PLACEHOLDER, ItemStatus.NOTE -> colors.ink3
    }
    Canvas(modifier.size(size).semantics { description?.let { contentDescription = it } }) {
        statusGlyph(status, color, colors.surface)
    }
}

/** The glyph for [status] in this draw scope's size: the one drawing for a status icon and the flat list row. */
fun DrawScope.statusGlyph(status: ItemStatus, color: Color, mark: Color) {
    val unit = size.minDimension / GRID
    when (status) {
        ItemStatus.OPEN -> ring(color, unit)
        ItemStatus.WAITING -> {
            ring(color, unit)
            drawCircle(color, radius = 2.2f * unit, center = center)
        }
        ItemStatus.OVERDUE -> overdue(color, unit)
        ItemStatus.DONE -> done(color, mark, unit)
        ItemStatus.PLACEHOLDER -> ring(color, unit, dashed = true)
        ItemStatus.NOTE -> note(color, unit)
    }
}

private fun DrawScope.ring(color: Color, unit: Float, dashed: Boolean = false) {
    drawCircle(
        color = color,
        radius = RING_RADIUS * unit,
        center = center,
        style = Stroke(
            width = RING_STROKE * unit,
            pathEffect = if (dashed) PathEffect.dashPathEffect(DASH.map { it * unit }.toFloatArray()) else null
        )
    )
}

/**
 * An outlined diamond with "!" at the ring's weight: the shape says overdue, and a list of overdue rows stays a list,
 * not a column of solid red blocks.
 */
private fun DrawScope.overdue(color: Color, unit: Float) {
    val diamond = Path().apply {
        moveTo(9f * unit, 2.2f * unit)
        lineTo(15.8f * unit, 9f * unit)
        lineTo(9f * unit, 15.8f * unit)
        lineTo(2.2f * unit, 9f * unit)
        close()
    }
    drawPath(diamond, color, style = Stroke(RING_STROKE * unit, join = StrokeJoin.Round))
    drawLine(color, Offset(9f * unit, 5.6f * unit), Offset(9f * unit, 9.4f * unit), RING_STROKE * unit, StrokeCap.Round)
    drawCircle(color, radius = 0.9f * unit, center = Offset(9f * unit, 12f * unit))
}

private fun DrawScope.done(color: Color, mark: Color, unit: Float) {
    drawCircle(color, radius = 8f * unit, center = center)
    val check = Path().apply {
        moveTo(5.4f * unit, 9.2f * unit)
        lineTo(7.8f * unit, 11.6f * unit)
        lineTo(12.6f * unit, 6.6f * unit)
    }
    drawPath(check, mark, style = Stroke(MARK_STROKE * unit, cap = StrokeCap.Round, join = StrokeJoin.Round))
}

private fun DrawScope.note(color: Color, unit: Float) {
    val page = Path().apply {
        moveTo(4.5f * unit, 1.8f * unit)
        lineTo(10.5f * unit, 1.8f * unit)
        lineTo(14f * unit, 5.3f * unit)
        lineTo(14f * unit, 16.2f * unit)
        lineTo(4.5f * unit, 16.2f * unit)
        close()
        moveTo(10.5f * unit, 1.8f * unit)
        lineTo(10.5f * unit, 5.3f * unit)
        lineTo(14f * unit, 5.3f * unit)
    }
    drawPath(page, color, style = Stroke(1.5f * unit, join = StrokeJoin.Round))
}
