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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.Insights
import app.notesmcp.android.domain.model.ProjectStat
import app.notesmcp.android.ui.common.ActivityChart
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.designsystem.components.AppRichText
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ProgressBar
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import java.util.Locale

/** Totals as one line, open work per project, and created versus done over the last two weeks. */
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
    item(key = "counts") { CountsLine(insights) }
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
                projectCounts(stat),
                style = AppTheme.type.number,
                color = AppTheme.colors.ink3
            )
        }
        // A bar with nothing done is an empty track on every row; it shows once there is progress to show.
        if (stat.done > 0) ProgressBar(if (stat.total > 0) stat.done.toFloat() / stat.total else 0f)
    }
}

/** "8 open", or "7 open · 3 done" once something is done: a done count of 0 is the default, not news. */
@Composable
private fun projectCounts(stat: ProjectStat): String = if (stat.done > 0) {
    stringResource(R.string.insights_project_counts, stat.open, stat.done)
} else {
    stringResource(R.string.insights_project_open, stat.open)
}

/**
 * The three totals as one line, "550 total · 244 open · 306 done": figures in ink, words in ink3,
 * read by TalkBack as one stop.
 */
@Composable
private fun CountsLine(insights: Insights) {
    val figures = listOf(insights.total, insights.open, insights.done)
    val text = stringResource(R.string.insights_counts, figures[0], figures[1], figures[2])
    val spoken = stringResource(R.string.insights_counts_description, figures[0], figures[1], figures[2])
    AppRichText(
        figuresInk(text, figures.map { String.format(Locale.getDefault(), "%d", it) }, AppTheme.colors.ink),
        modifier = Modifier.fillMaxWidth()
            .padding(horizontal = Spacing.lg, vertical = Spacing.sm)
            .clearAndSetSemantics { contentDescription = spoken },
        style = AppTheme.type.number,
        color = AppTheme.colors.ink3
    )
}

/** [text] with each of [figures], found in order, drawn in [ink]; the rest keeps the line's colour. */
internal fun figuresInk(text: String, figures: List<String>, ink: Color): AnnotatedString = buildAnnotatedString {
    append(text)
    var from = 0
    for (figure in figures) {
        val at = text.indexOf(figure, from)
        if (at < 0) break
        addStyle(SpanStyle(color = ink), at, at + figure.length)
        from = at + figure.length
    }
}
