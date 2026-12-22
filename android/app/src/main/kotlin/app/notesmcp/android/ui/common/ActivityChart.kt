package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.insights.ChartDays
import app.notesmcp.android.domain.model.DayCount
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.BarChart
import app.notesmcp.android.ui.designsystem.components.BarPair
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/**
 * Created versus done over two weeks, for Today and Insights: a one-line summary ("16 created, 0 done in 14 days")
 * over a chart of every day in the span, quiet days included, labelled with the day of the month.
 */
@Composable
fun ActivityChart(days: List<DayCount>, modifier: Modifier = Modifier) {
    val span = ChartDays.fill(days)
    val created = span.sumOf { it.created }
    val done = span.sumOf { it.done }
    Column(modifier.padding(horizontal = Spacing.lg), verticalArrangement = Arrangement.spacedBy(Spacing.sm)) {
        AppText(
            // The heading above already names the span ("last 14 days").
            stringResource(R.string.insights_chart_summary, created, done),
            style = AppTheme.type.secondary,
            color = AppTheme.colors.ink2
        )
        BarChart(
            data = span.map { BarPair(it.day.takeLast(DAY_OF_MONTH).trimStart('0'), it.created, it.done) },
            firstLabel = stringResource(R.string.insights_created),
            secondLabel = stringResource(R.string.insights_done),
            description = stringResource(R.string.insights_chart_description, created, done)
        )
    }
}

private const val DAY_OF_MONTH = 2
