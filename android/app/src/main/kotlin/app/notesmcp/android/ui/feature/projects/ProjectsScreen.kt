package app.notesmcp.android.ui.feature.projects

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.rememberScrollState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.model.ProjectDetail
import app.notesmcp.android.domain.model.ProjectSummary
import app.notesmcp.android.domain.project.ProjectTree
import app.notesmcp.android.ui.common.FieldRow
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.LocalRecentProjects
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.NoteRow
import app.notesmcp.android.ui.common.ProjectPicker
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.dateTime
import app.notesmcp.android.ui.common.toRowContent
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ConfirmDialog
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.ProgressBar
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing

@Composable
fun ProjectsRoute(
    viewModel: ResourceViewModel<List<ProjectSummary>>,
    catalog: CatalogActionsViewModel,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    val catalogState by catalog.state.collectAsStateWithLifecycle()
    val saved by viewModel.state.collectAsStateWithLifecycle()
    val nodes = ProjectTree.ordered((saved as? ResourceState.Content)?.value.orEmpty())
    val recent = LocalRecentProjects.current
    // Where the new project goes is chosen first; the name dialog then says where it will be created.
    var choosingParent by rememberSaveable { mutableStateOf(false) }
    var naming by rememberSaveable { mutableStateOf<String?>(null) }
    Box(modifier) {
        ResourceRoute(viewModel, stringResource(R.string.projects_title)) { projects ->
            projectRows(projects, catalogState.available, catalog::onEvent, { choosingParent = true }, onOpen)
        }
        CatalogToast(catalogState.notice, catalog::onEvent, Modifier.align(Alignment.BottomCenter))
        ProjectPicker(
            visible = choosingParent,
            title = stringResource(R.string.projects_new_where),
            nodes = nodes,
            recentIds = recent.ids,
            onPick = { id ->
                choosingParent = false
                naming = id ?: TOP_LEVEL
            },
            onDismiss = { choosingParent = false },
            noneLabel = stringResource(R.string.project_top_level)
        )
    }
    naming?.let { where ->
        val parent = where.takeUnless { it == TOP_LEVEL }
        NewProjectDialog(ProjectTree.pathOf(parent, nodes.map { it.project }), { naming = null }) { name ->
            naming = null
            parent?.let(recent.picked)
            catalog.onEvent(CatalogEvent.Run(CatalogAction.CreateProject(name, parentId = parent)))
        }
    }
}

private const val TOP_LEVEL = "<top>"

/** Name a new project; [parentPath] (null for top level) is said in the title so its place is never a surprise. */
@Composable
internal fun NewProjectDialog(parentPath: String?, onDismiss: () -> Unit, onSave: (String) -> Unit) {
    NameDialog(
        title = parentPath?.let { stringResource(R.string.projects_new_inside, it) }
            ?: stringResource(R.string.projects_new_title),
        label = stringResource(R.string.project_name_label),
        initial = "",
        onSave = onSave,
        onDismiss = onDismiss,
        maxLength = ProjectTree.MAX_NAME
    )
}

internal fun LazyListScope.projectRows(
    projects: List<ProjectSummary>,
    available: Boolean,
    onCatalog: (CatalogEvent) -> Unit,
    onCreate: () -> Unit,
    onOpen: (String) -> Unit
) {
    item(key = "new", contentType = "actions") {
        Guarded(available, { onCatalog(CatalogEvent.TappedUnavailable) }) {
            AppButton(
                stringResource(R.string.projects_new),
                onCreate,
                Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
                enabled = available
            )
        }
    }
    if (projects.isEmpty()) item(key = "empty") { EmptyState(stringResource(R.string.projects_empty)) }
    val nodes = ProjectTree.ordered(projects)
    items(nodes.size, key = { "project:${nodes[it].project.id}" }, contentType = { "project" }) { index ->
        val node = nodes[index]
        ListRow(
            // A folder, not the open ring, so a project never reads as an unchecked task; nesting by indent.
            RowContent(
                node.project.name,
                ItemStatus.OPEN,
                meta = node.project.openTasks?.let {
                    listOf(pluralStringResource(R.plurals.project_open_tasks, it, it))
                }.orEmpty(),
                speakable = node.path,
                iconRes = R.drawable.ic_projects
            ),
            { onOpen(node.project.id) },
            Modifier.padding(start = Spacing.md + Spacing.xl * node.depth, end = Spacing.md)
        )
    }
}

/** One project: health, progress, the latest updates, its tasks and its notes. */
@Composable
fun ProjectRoute(
    viewModel: ResourceViewModel<ProjectDetail>,
    catalog: CatalogActionsViewModel,
    projects: List<ProjectSummary>,
    onBack: () -> Unit,
    onOpenItem: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    val catalogState by catalog.state.collectAsStateWithLifecycle()
    var dialog by rememberSaveable { mutableStateOf(ProjectDialog.NONE) }
    val resource by viewModel.state.collectAsStateWithLifecycle()
    val current = (resource as? ResourceState.Content)?.value
    val notice = catalogState.notice
    LaunchedEffect(notice?.id) {
        if (notice is CatalogNotice.Done && notice.action is CatalogAction.ArchiveProject) onBack()
    }
    Box(modifier) {
        // The breadcrumb ("Payments / Ledger") sits above the title, so a sub-project is never mistaken.
        val crumb = { project: ProjectDetail ->
            ProjectTree.ancestors(project.id, projects).joinToString(ProjectTree.SEPARATOR) { it.name }.ifBlank { null }
        }
        ResourceRoute(viewModel, stringResource(R.string.project_title), onBack = onBack, subtitle = crumb) { project ->
            projectHeader(project)
            projectActions(catalogState, catalog::onEvent) { dialog = it }
            projectUpdates(project)
            projectTasks(project, onOpenItem)
            projectNotes(project, onOpenItem)
        }
        CatalogToast(notice, catalog::onEvent, Modifier.align(Alignment.BottomCenter))
    }
    if (current != null) {
        ProjectDialogs(current, projects, dialog, { dialog = ProjectDialog.NONE }, catalog::onEvent)
    }
}

private enum class ProjectDialog { NONE, RENAME, ARCHIVE, MOVE, NEW_INSIDE }

private fun LazyListScope.projectActions(
    state: CatalogUiState,
    onEvent: (CatalogEvent) -> Unit,
    open: (ProjectDialog) -> Unit
) {
    item(key = "actions", contentType = "actions") {
        Row(
            Modifier.horizontalScroll(rememberScrollState()).padding(horizontal = Spacing.lg, vertical = Spacing.sm),
            horizontalArrangement = Arrangement.spacedBy(Spacing.sm)
        ) {
            val explain = { onEvent(CatalogEvent.TappedUnavailable) }
            Guarded(state.available, explain) {
                AppButton(stringResource(R.string.action_rename), {
                    open(ProjectDialog.RENAME)
                }, enabled = state.available)
            }
            Guarded(state.available, explain) {
                AppButton(stringResource(R.string.project_move), {
                    open(ProjectDialog.MOVE)
                }, enabled = state.available)
            }
            Guarded(state.available, explain) {
                AppButton(stringResource(R.string.project_new_inside), {
                    open(ProjectDialog.NEW_INSIDE)
                }, enabled = state.available)
            }
            Guarded(state.available, explain) {
                AppButton(stringResource(R.string.action_archive), {
                    open(ProjectDialog.ARCHIVE)
                }, enabled = state.available)
            }
        }
    }
}

@Composable
private fun ProjectDialogs(
    project: ProjectDetail,
    projects: List<ProjectSummary>,
    dialog: ProjectDialog,
    close: () -> Unit,
    onEvent: (CatalogEvent) -> Unit
) {
    val recent = LocalRecentProjects.current
    when (dialog) {
        ProjectDialog.NONE -> Unit
        ProjectDialog.MOVE -> ProjectPicker(
            visible = true,
            title = stringResource(R.string.project_move_title),
            nodes = ProjectTree.moveTargets(project.id, projects),
            recentIds = recent.ids,
            onPick = { parent ->
                close()
                parent?.let(recent.picked)
                onEvent(CatalogEvent.Run(CatalogAction.MoveProject(project.id, parent)))
            },
            onDismiss = close,
            noneLabel = stringResource(R.string.project_top_level)
        )
        ProjectDialog.NEW_INSIDE -> NewProjectDialog(ProjectTree.pathOf(project.id, projects) ?: project.name, close) {
            close()
            onEvent(CatalogEvent.Run(CatalogAction.CreateProject(it, parentId = project.id)))
        }
        ProjectDialog.RENAME -> NameDialog(
            title = stringResource(R.string.project_rename_title),
            label = stringResource(R.string.project_name_label),
            initial = project.name,
            onSave = { name ->
                close()
                onEvent(CatalogEvent.Run(CatalogAction.RenameProject(project.id, name)))
            },
            onDismiss = close,
            maxLength = ProjectTree.MAX_NAME
        )
        ProjectDialog.ARCHIVE -> ConfirmDialog(
            title = stringResource(R.string.project_archive_title),
            message = stringResource(R.string.project_archive_message, project.name),
            confirmLabel = stringResource(R.string.action_archive),
            onConfirm = {
                close()
                onEvent(CatalogEvent.Run(CatalogAction.ArchiveProject(project.id)))
            },
            onDismiss = close,
            cancelLabel = stringResource(R.string.action_cancel)
        )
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
    items(project.updates.size, key = { "update:${project.updates[it].id}" }, contentType = { "update" }) { index ->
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
    items(project.tasks.size, key = { "task:${project.tasks[it].id}" }, contentType = { "task" }) { index ->
        val task = project.tasks[index]
        ListRow(task.toRowContent(), { onOpenItem(task.id) }, Modifier.padding(horizontal = Spacing.md))
    }
}

private fun LazyListScope.projectNotes(project: ProjectDetail, onOpenItem: (String) -> Unit) {
    if (project.notes.isEmpty()) return
    item(key = "notes-title") {
        SectionHeader(stringResource(R.string.nav_notes), count = project.notes.size.toString())
    }
    items(project.notes.size, key = { "note:${project.notes[it].id}" }, contentType = { "note" }) { index ->
        NoteRow(project.notes[index], onClick = { onOpenItem(project.notes[index].id) })
    }
}
