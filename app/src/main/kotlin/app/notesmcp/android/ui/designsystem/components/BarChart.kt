package app.notesmcp.android.ui.designsystem.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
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
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** One day of a two-series bar chart. */
data class BarPair(val label: String, val first: Int, val second: Int)

private val CHART_HEIGHT = 96.dp
private val LEGEND_DOT = 10.dp
private const val BAR_FILL = 0.8f

/** The chart always spans two weeks, so one busy day does not stretch to fill the width. */
private const val AXIS_DAYS = 14

/**
 * Two bars per day (for example created and done). [description] is read out in full for screen readers, because
 * the picture alone says nothing to them; the legend names both series so colour is never the only cue.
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
    val peak = (data.maxOfOrNull { maxOf(it.first, it.second) } ?: 0).coerceAtLeast(1)
    Column(
        modifier.fillMaxWidth().semantics {
            contentDescription = description
        },
        verticalArrangement = Arrangement.spacedBy(Spacing.sm)
    ) {
        Canvas(Modifier.fillMaxWidth().height(CHART_HEIGHT)) {
            if (data.isEmpty()) return@Canvas
            val slots = maxOf(data.size, AXIS_DAYS)
            val slot = size.width / slots
            val first = slots - data.size
            val bar = slot * BAR_FILL / 2
            val radius = CornerRadius(2.dp.toPx())
            data.forEachIndexed { index, pair ->
                val left = (first + index) * slot + (slot - bar * 2) / 2
                listOf(pair.first to colors.ink3, pair.second to colors.ink).forEachIndexed { series, (value, color) ->
                    val height = size.height * value / peak
                    drawRoundRect(
                        color,
                        Offset(left + series * bar, size.height - height),
                        Size(bar, height.coerceAtLeast(1f)),
                        radius
                    )
                }
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(Spacing.lg), verticalAlignment = Alignment.CenterVertically) {
            Legend(firstLabel, colors.ink3)
            Legend(secondLabel, colors.ink)
        }
    }
}

@Composable
private fun Legend(label: String, color: androidx.compose.ui.graphics.Color) {
    Row(horizontalArrangement = Arrangement.spacedBy(Spacing.xs), verticalAlignment = Alignment.CenterVertically) {
        Canvas(Modifier.size(LEGEND_DOT)) { drawCircle(color) }
        AppText(label, style = AppTheme.type.caption, color = AppTheme.colors.ink2)
    }
}
