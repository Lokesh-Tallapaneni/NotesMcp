package app.notesmcp.android.ui.designsystem.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** One day of a two-series bar chart; [label] is the short axis text under it ("27"). */
data class BarPair(val label: String, val first: Int, val second: Int)

private val CHART_HEIGHT = 112.dp
private val VALUE_SPACE = 16.dp
private val LEGEND_DOT = 10.dp
private const val BAR_FILL = 0.8f

/** Every other day is labelled (ending on the last), so two weeks of labels fit a phone without crowding. */
private const val LABEL_EVERY = 2

/**
 * Two bars per day (for example created and done), each with its value above it when it is not zero, and day labels
 * under the axis. The series use two distinct colours and the legend names both, so colour is never the only cue;
 * [description] is read out in full for screen readers.
 */
@Composable
fun BarChart(
    data: List<BarPair>,
    firstLabel: String,
    secondLabel: String,
    description: String,
    modifier: Modifier = Modifier
) {
    val colors = AppTheme.colors
    val series = listOf(colors.ink, colors.positive)
    val measurer = rememberTextMeasurer()
    val valueStyle = AppTheme.type.caption.copy(color = colors.ink2, textAlign = TextAlign.Center)
    Column(
        modifier.fillMaxWidth().semantics { contentDescription = description },
        verticalArrangement = Arrangement.spacedBy(Spacing.xs)
    ) {
        Canvas(Modifier.fillMaxWidth().height(CHART_HEIGHT)) {
            if (data.isNotEmpty()) drawBars(data, series, measurer, valueStyle)
        }
        AxisLabels(data)
        Row(horizontalArrangement = Arrangement.spacedBy(Spacing.lg), verticalAlignment = Alignment.CenterVertically) {
            Legend(firstLabel, series[0])
            Legend(secondLabel, series[1])
        }
    }
}

private fun DrawScope.drawBars(data: List<BarPair>, series: List<Color>, measurer: TextMeasurer, style: TextStyle) {
    val peak = data.maxOf { maxOf(it.first, it.second) }.coerceAtLeast(1)
    val top = VALUE_SPACE.toPx()
    val room = size.height - top
    val slot = size.width / data.size
    val bar = slot * BAR_FILL / 2
    val radius = CornerRadius(2.dp.toPx())
    data.forEachIndexed { index, pair ->
        val left = index * slot + (slot - bar * 2) / 2
        listOf(pair.first, pair.second).forEachIndexed { which, value ->
            val height = room * value / peak
            val x = left + which * bar
            drawRoundRect(series[which], Offset(x, size.height - height), Size(bar, height.coerceAtLeast(1f)), radius)
            if (value > 0) {
                val text = measurer.measure(value.toString(), style)
                val textX = x + (bar - text.size.width) / 2
                drawText(text, topLeft = Offset(textX, size.height - height - text.size.height))
            }
        }
    }
}

@Composable
private fun AxisLabels(data: List<BarPair>) {
    Row(Modifier.fillMaxWidth()) {
        data.forEachIndexed { index, pair ->
            Box(Modifier.weight(1f), contentAlignment = Alignment.Center) {
                if ((data.size - 1 - index) % LABEL_EVERY == 0) {
                    AppText(pair.label, style = AppTheme.type.caption, color = AppTheme.colors.ink3, maxLines = 1)
                }
            }
        }
    }
}

@Composable
private fun Legend(label: String, color: Color) {
    Row(horizontalArrangement = Arrangement.spacedBy(Spacing.xs), verticalAlignment = Alignment.CenterVertically) {
        Canvas(Modifier.size(LEGEND_DOT)) { drawCircle(color) }
        AppText(label, style = AppTheme.type.caption, color = AppTheme.colors.ink2)
    }
}
