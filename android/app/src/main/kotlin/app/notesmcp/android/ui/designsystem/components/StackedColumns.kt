package app.notesmcp.android.ui.designsystem.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.RoundRect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.dp
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes

private val HEIGHT = 150.dp
private val AXIS_ROOM = 24.dp
private val LABEL_ROOM = 20.dp
private val TOP_ROOM = 8.dp
private val WIDEST = 20.dp
private val PART_GAP = 2.dp
private val ROUNDING = 4.dp
private const val COLUMN_SHARE = 0.6f

/** Every fourth column is labelled, ending on the last, so two weeks of "27 Dec" fit a phone. */
private const val LABEL_EVERY = 4

private class ColumnInk(val first: Color, val second: Color, val grid: Color)

/**
 * One column a day, [BarPair.second] standing on [BarPair.first], over a grid at 0, half and the top, as the web
 * draws it. The caller names the two colours in a legend; [description] is read out in full for screen readers.
 */
@Composable
fun StackedColumns(data: List<BarPair>, description: String, modifier: Modifier = Modifier) {
    val colors = AppTheme.colors
    val ink = ColumnInk(colors.accent, colors.lineCtl, colors.line)
    val measurer = rememberTextMeasurer()
    val style = AppTheme.type.caption.copy(color = colors.ink3)
    Canvas(modifier.fillMaxWidth().height(HEIGHT).semantics { contentDescription = description }) {
        if (data.isEmpty()) return@Canvas
        val max = axisTop(data.maxOf { it.first + it.second })
        drawGrid(max, ink.grid, measurer, style)
        drawColumns(data, max, ink)
        drawLabels(data, measurer, style)
    }
}

/** The top of the axis: even, so its half is a whole number, and never less than 2. */
internal fun axisTop(largest: Int): Int = maxOf(2, (largest + 1) / 2 * 2)

private fun DrawScope.yOf(value: Float, max: Int): Float {
    val top = TOP_ROOM.toPx()
    return top + (size.height - LABEL_ROOM.toPx() - top) * (1 - value / max)
}

private fun DrawScope.drawGrid(max: Int, color: Color, measurer: TextMeasurer, style: TextStyle) {
    listOf(0, max / 2, max).forEach { value ->
        val y = yOf(value.toFloat(), max)
        drawLine(color, Offset(AXIS_ROOM.toPx(), y), Offset(size.width, y), Sizes.hairline.toPx())
        val text = measurer.measure(value.toString(), style)
        drawText(text, topLeft = Offset(0f, y - text.size.height / 2f))
    }
}

private fun DrawScope.drawColumns(data: List<BarPair>, max: Int, ink: ColumnInk) {
    val slot = (size.width - AXIS_ROOM.toPx()) / data.size
    val width = minOf(WIDEST.toPx(), slot * COLUMN_SHARE)
    data.forEachIndexed { index, day ->
        val left = AXIS_ROOM.toPx() + slot * index + (slot - width) / 2
        val join = yOf(day.first.toFloat(), max)
        if (day.first > 0) {
            column(ink.first, Rect(left, join, left + width, yOf(0f, max)), rounded = day.second == 0)
        }
        if (day.second > 0) {
            // A part standing on another starts a little above it, so the two read apart without their colours.
            val bottom = if (day.first > 0) join - PART_GAP.toPx() else join
            val top = yOf((day.first + day.second).toFloat(), max)
            column(ink.second, Rect(left, top, left + width, bottom), rounded = true)
        }
    }
}

private fun DrawScope.column(color: Color, area: Rect, rounded: Boolean) {
    val corner = CornerRadius(if (rounded) minOf(ROUNDING.toPx(), area.height) else 0f)
    drawPath(Path().apply { addRoundRect(RoundRect(area, topLeft = corner, topRight = corner)) }, color)
}

private fun DrawScope.drawLabels(data: List<BarPair>, measurer: TextMeasurer, style: TextStyle) {
    val slot = (size.width - AXIS_ROOM.toPx()) / data.size
    data.forEachIndexed { index, day ->
        if ((data.size - 1 - index) % LABEL_EVERY != 0) return@forEachIndexed
        val text = measurer.measure(day.label, style, maxLines = 1)
        val centred = AXIS_ROOM.toPx() + slot * (index + HALF) - text.size.width / 2f
        // The last label ends with the chart instead of running past its edge.
        drawText(text, topLeft = Offset(minOf(centred, size.width - text.size.width), size.height - text.size.height))
    }
}

private const val HALF = 0.5f
