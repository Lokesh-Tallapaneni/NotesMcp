package app.notesmcp.android.ui.feature.today

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.ProjectLoad
import app.notesmcp.android.domain.model.TodayExtras
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ProgressBar
import app.notesmcp.android.ui.designsystem.components.TouchTarget
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/**
 * Open work by project: the busiest few, under a heading that leads on to Insights, each row opening its project.
 * Pinned notes lead Notes and recent changes are Activity, so Today keeps to its task lists. Every key starts
 * with "extras-" so none can collide with the task sections above (act, hold, snooze).
 */
fun LazyListScope.todayExtraSections(
    extras: TodayExtras,
    onOpenProject: (String) -> Unit,
    onOpenInsights: () -> Unit
) {
    loadSection(extras, onOpenProject, onOpenInsights)
}

private const val LOAD_ROWS_SHOWN = 3

private fun LazyListScope.loadSection(
    extras: TodayExtras,
    onOpenProject: (String) -> Unit,
    onOpenInsights: () -> Unit
) {
    if (extras.byProject.isEmpty()) return
    val shown = extras.byProject.take(LOAD_ROWS_SHOWN)
    item(key = "extras-load-title", contentType = "section") {
        SectionHeader(
            stringResource(R.string.today_by_project),
            action = stringResource(R.string.today_see_insights) to onOpenInsights
        )
    }
    items(shown.size, key = { "extras-load:$it" }, contentType = { "load" }) {
        ProjectLoadRow(shown[it], onOpenProject)
    }
}

/** A project's counts and progress; the row opens the project, and "No project" (no id) is information only. */
@Composable
private fun ProjectLoadRow(load: ProjectLoad, onOpenProject: (String) -> Unit) {
    val id = load.projectId
    val body: @Composable () -> Unit = {
        Column(
            Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.sm),
            verticalArrangement = Arrangement.spacedBy(Spacing.xs)
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                AppText(load.project, modifier = Modifier.weight(1f), style = AppTheme.type.bodyStrong)
                AppText(loadText(load), style = AppTheme.type.number, color = AppTheme.colors.ink3)
            }
            ProgressBar(load.progress)
        }
    }
    if (id == null) {
        body()
    } else {
        TouchTarget(onClick = { onOpenProject(id) }, modifier = Modifier.fillMaxWidth()) { body() }
    }
}

/** One count of a project's load, ready to be said ("3 open"). */
internal data class LoadCount(val label: Int, val value: Int)

/** Only the counts that are not zero, so a quiet project reads short. */
internal fun loadCounts(load: ProjectLoad): List<LoadCount> = listOf(
    LoadCount(R.string.today_load_open, load.open),
    LoadCount(R.string.today_load_overdue, load.overdue),
    LoadCount(R.string.today_load_waiting, load.waiting),
    LoadCount(R.string.today_load_done, load.done)
).filter { it.value > 0 }

@Composable
private fun loadText(load: ProjectLoad): String =
    loadCounts(load).map { stringResource(it.label, it.value) }.joinToString(" · ")
