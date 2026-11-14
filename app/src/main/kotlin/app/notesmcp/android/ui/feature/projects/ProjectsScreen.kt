package app.notesmcp.android.ui.feature.projects

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.ProjectDetail
import app.notesmcp.android.domain.model.ProjectSummary
import app.notesmcp.android.ui.common.FieldRow
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.NoteRow
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.dateTime
import app.notesmcp.android.ui.common.toRowContent
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.ProgressBar
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing

@Composable
fun ProjectsRoute(
    viewModel: ResourceViewModel<List<ProjectSummary>>,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    ResourceRoute(viewModel, stringResource(R.string.projects_title), modifier) { projects ->
        if (projects.isEmpty()) item(key = "empty") { MutedText(stringResource(R.string.projects_empty)) }
        items(projects.size, key = { projects[it].id }, contentType = { "project" }) { index ->
            val project = projects[index]
            ListRow(
                RowContent(project.name, ItemStatus.OPEN),
                { onOpen(project.id) },
                Modifier.padding(horizontal = Spacing.md)
            )
        }
    }
}

/** One project: health, progress, the latest updates, its tasks and its notes. */
@Composable
fun ProjectRoute(
    viewModel: ResourceViewModel<ProjectDetail>,
    onBack: () -> Unit,
    onOpenItem: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    ResourceRoute(viewModel, stringResource(R.string.project_title), modifier, onBack) { project ->
        projectHeader(project)
        projectUpdates(project)
        projectTasks(project, onOpenItem)
        projectNotes(project, onOpenItem)
    }
}

private fun LazyListScope.projectHeader(project: ProjectDetail) {
    item(key = "name") {
        AppText(project.name, modifier = Modifier.padding(horizontal = Spacing.lg), style = AppTheme.type.sectionTitle)
    }
    item(key = "progress") {
        Row(
            Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.md),
            verticalAlignment = Alignment.CenterVertically
        ) {
            ProgressBar(if (project.total > 0) project.done.toFloat() / project.total else 0f, Modifier.weight(1f))
            AppText(
                stringResource(R.string.item_progress, project.done, project.total),
                modifier = Modifier.padding(start = Spacing.md),
                style = AppTheme.type.number
            )
        }
    }
    item(key = "facts") { ProjectFacts(project) }
}

@Composable
private fun ProjectFacts(project: ProjectDetail) {
    Column {
        project.health?.let { FieldRow(stringResource(R.string.project_health), it.replace('_', ' ')) }
        if (project.overdue > 0) FieldRow(stringResource(R.string.tasks_tab_overdue), project.overdue.toString())
        if (project.waiting > 0) FieldRow(stringResource(R.string.tasks_tab_waiting), project.waiting.toString())
        project.targetAt?.let { target ->
            val days = project.daysToTarget
            val left = days?.let {
                " (" + pluralStringResource(R.plurals.project_days_to_target, it, it) + ")"
            }.orEmpty()
            FieldRow(stringResource(R.string.project_target), dateTime(target) + left)
        }
    }
}

private fun LazyListScope.projectUpdates(project: ProjectDetail) {
    if (project.updates.isEmpty()) return
    item(key = "updates-title") {
        SectionHeader(stringResource(R.string.project_updates), count = project.updates.size.toString())
    }
    items(project.updates.size, key = { "u-${project.updates[it].id}" }, contentType = { "update" }) { index ->
        val update = project.updates[index]
        Column(Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.xs)) {
            AppText(update.body)
            MutedText(
                listOfNotNull(
                    update.author,
                    update.health?.replace('_', ' '),
                    dateTime(update.createdAt)
                ).joinToString(" · ")
            )
        }
    }
}

private fun LazyListScope.projectTasks(project: ProjectDetail, onOpenItem: (String) -> Unit) {
    item(key = "tasks-title") {
        SectionHeader(stringResource(R.string.nav_tasks), count = project.tasks.size.toString())
    }
    if (project.tasks.isEmpty()) item(key = "tasks-empty") { MutedText(stringResource(R.string.project_no_tasks)) }
    items(project.tasks.size, key = { "t-${project.tasks[it].id}" }, contentType = { "task" }) { index ->
        val task = project.tasks[index]
        ListRow(task.toRowContent(), { onOpenItem(task.id) }, Modifier.padding(horizontal = Spacing.md))
    }
}

private fun LazyListScope.projectNotes(project: ProjectDetail, onOpenItem: (String) -> Unit) {
    if (project.notes.isEmpty()) return
    item(key = "notes-title") {
        SectionHeader(stringResource(R.string.nav_notes), count = project.notes.size.toString())
    }
    items(project.notes.size, key = { "n-${project.notes[it].id}" }, contentType = { "note" }) { index ->
        NoteRow(project.notes[index], onClick = { onOpenItem(project.notes[index].id) })
    }
}
