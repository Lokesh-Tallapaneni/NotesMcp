package app.notesmcp.android.ui.feature.insights

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.semantics
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.Insights
import app.notesmcp.android.domain.model.ProjectStat
import app.notesmcp.android.ui.common.ActivityChart
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.Panel
import app.notesmcp.android.ui.designsystem.components.ProgressBar
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** Totals, open work per project, and created versus done over the last two weeks. */
@Composable
fun InsightsRoute(
    viewModel: ResourceViewModel<Insights>,
    modifier: Modifier = Modifier,
    onOpenProject: (String) -> Unit = {}
) {
    ResourceRoute(viewModel, stringResource(R.string.insights_title), modifier) { insights ->
        insightsRows(insights, onOpenProject)
    }
}

internal fun LazyListScope.insightsRows(insights: Insights, onOpenProject: (String) -> Unit = {}) {
    item(key = "tiles") {
        Row(
            Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.sm),
            horizontalArrangement = Arrangement.spacedBy(Spacing.md)
        ) {
            Tile(stringResource(R.string.insights_total), insights.total, Modifier.weight(1f))
            Tile(stringResource(R.string.insights_open), insights.open, Modifier.weight(1f))
            Tile(stringResource(R.string.insights_done), insights.done, Modifier.weight(1f))
        }
    }
    if (insights.days.isNotEmpty()) {
        item(key = "chart-title") { SectionHeader(stringResource(R.string.insights_chart)) }
        item(key = "chart") { ActivityChart(insights.days) }
    }
    if (insights.byProject.isNotEmpty()) {
        item(key = "projects-title") { SectionHeader(stringResource(R.string.insights_by_project)) }
    }
    // Keyed by project, so a refresh that reorders the rows moves them instead of redrawing them.
    items(insights.byProject.size, key = { "p-${insights.byProject[it].projectId}" }, contentType = { "project" }) {
        ProjectStatRow(insights.byProject[it], onOpenProject)
    }
}

/** One project's open and done work; a tap opens the project, as a project's name does on Today. */
@Composable
private fun ProjectStatRow(stat: ProjectStat, onOpenProject: (String) -> Unit) {
    Column(
        Modifier.fillMaxWidth()
            .heightIn(min = Sizes.touchTarget)
            .clickable(
                enabled = stat.known,
                onClickLabel = stringResource(R.string.item_open_project)
            ) { onOpenProject(stat.projectId) }
            .padding(horizontal = Spacing.lg, vertical = Spacing.sm),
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

@Composable
private fun Tile(label: String, value: Int, modifier: Modifier = Modifier) {
    // One TalkBack stop per tile: "12, Total", not the number and its label apart.
    Panel(modifier.semantics(mergeDescendants = true) {}) {
        AppText(value.toString(), style = AppTheme.type.stat)
        AppText(label, style = AppTheme.type.secondary, color = AppTheme.colors.ink3)
    }
}
