package app.notesmcp.android.ui.feature.insights

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.Insights
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.BarChart
import app.notesmcp.android.ui.designsystem.components.BarPair
import app.notesmcp.android.ui.designsystem.components.Panel
import app.notesmcp.android.ui.designsystem.components.ProgressBar
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** Totals, open work per project, and created versus done over the last two weeks. */
@Composable
fun InsightsRoute(viewModel: ResourceViewModel<Insights>, modifier: Modifier = Modifier) {
    ResourceRoute(viewModel, stringResource(R.string.insights_title), modifier) { insights ->
        item(key = "tiles") {
            Row(
                Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.sm),
                horizontalArrangement = Arrangement.spacedBy(Spacing.md)
            ) {
                Tile(stringResource(R.string.insights_total), insights.total, Modifier.weight(1f))
                Tile(stringResource(R.string.insights_open), insights.byProject.sumOf { it.open }, Modifier.weight(1f))
                Tile(stringResource(R.string.insights_done), insights.byProject.sumOf { it.done }, Modifier.weight(1f))
            }
        }
        item(key = "chart-title") { SectionHeader(stringResource(R.string.insights_chart)) }
        item(key = "chart") {
            if (insights.days.isEmpty()) {
                MutedText(stringResource(R.string.insights_no_activity))
            } else {
                val created = insights.days.sumOf { it.created }
                val done = insights.days.sumOf { it.done }
                BarChart(
                    data = insights.days.map { BarPair(it.day, it.created, it.done) },
                    firstLabel = stringResource(R.string.insights_created),
                    secondLabel = stringResource(R.string.insights_done),
                    description = stringResource(R.string.insights_chart_description, created, done),
                    modifier = Modifier.padding(horizontal = Spacing.lg)
                )
            }
        }
        item(key = "projects-title") { SectionHeader(stringResource(R.string.insights_by_project)) }
        items(insights.byProject.size, key = { "p-$it" }, contentType = { "project" }) { index ->
            val stat = insights.byProject[index]
            Column(
                Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.sm),
                verticalArrangement = Arrangement.spacedBy(Spacing.xs)
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    AppText(stat.projectName, modifier = Modifier.weight(1f), style = AppTheme.type.bodyStrong)
                    AppText(
                        stringResource(R.string.insights_project_counts, stat.open, stat.done),
                        style = AppTheme.type.number,
                        color = AppTheme.colors.ink3
                    )
                }
                ProgressBar(if (stat.total > 0) stat.done.toFloat() / stat.total else 0f)
            }
        }
    }
}

@Composable
private fun Tile(label: String, value: Int, modifier: Modifier = Modifier) {
    Panel(modifier) {
        AppText(value.toString(), style = AppTheme.type.stat)
        AppText(label, style = AppTheme.type.secondary, color = AppTheme.colors.ink3)
    }
}
