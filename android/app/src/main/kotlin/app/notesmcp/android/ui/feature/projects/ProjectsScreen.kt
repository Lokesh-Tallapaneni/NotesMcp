package app.notesmcp.android.ui.feature.projects

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.format.Markdown
import app.notesmcp.android.domain.format.dueDay
import app.notesmcp.android.domain.model.ProjectDetail
import app.notesmcp.android.domain.model.ProjectSummary
import app.notesmcp.android.domain.project.ProjectTree
import app.notesmcp.android.ui.common.FieldRow
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.HeaderIconButton
import app.notesmcp.android.ui.common.LocalOpenItem
import app.notesmcp.android.ui.common.LocalRecentProjects
import app.notesmcp.android.ui.common.LocalServerZone
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.NoteRow
import app.notesmcp.android.ui.common.ProjectPicker
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.WhileVisible
import app.notesmcp.android.ui.common.dateTime
import app.notesmcp.android.ui.common.dayText
import app.notesmcp.android.ui.common.dueWords
import app.notesmcp.android.ui.common.rowWords
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ConfirmDialog
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.MenuItem
import app.notesmcp.android.ui.designsystem.components.ProgressBar
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.components.asHeading
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.feature.tasks.RowSelection
import app.notesmcp.android.ui.feature.tasks.SelectableTaskRow
import app.notesmcp.android.ui.feature.tasks.TaskSelecting
import app.notesmcp.android.ui.feature.tasks.WithTaskSelection
import app.notesmcp.android.ui.feature.tasks.headerFrame

@Composable
fun ProjectsRoute(
    viewModel: ResourceViewModel<List<ProjectSummary>>,
    catalog: CatalogActionsViewModel,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier,
    archived: ResourceViewModel<List<ProjectSummary>>? = null,
    /** The starred projects (from the sidebar list), each drawn with a filled star. */
    starred: Set<String> = emptySet()
) {
    val catalogState by catalog.state.collectAsStateWithLifecycle()
    val saved by viewModel.state.collectAsStateWithLifecycle()
    val archivedState = archived?.state?.collectAsStateWithLifecycle()
    val archivedList = (archivedState?.value as? ResourceState.Content)?.value.orEmpty()
    archived?.let { WhileVisible(it) { it.keepFresh() } }
    val nodes = ProjectTree.ordered((saved as? ResourceState.Content)?.value.orEmpty())
    val recent = LocalRecentProjects.current
    // Where the new project goes is chosen first; the name dialog then says where it will be created.
    var choosingParent by rememberSaveable { mutableStateOf(false) }
    var naming by rememberSaveable { mutableStateOf<String?>(null) }
    Box(modifier) {
        ResourceRoute(viewModel, stringResource(R.string.projects_title)) { projects ->
            projectRows(projects, catalogState.available, catalog::onEvent, { choosingParent = true }, starred, onOpen)
            archivedRows(archivedList, catalogState.available, catalog::onEvent)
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
    val creating = rememberPendingCatalog(catalogState.notice, catalog::onEvent) { naming = null }
    naming?.let { where ->
        val parent = where.takeUnless { it == TOP_LEVEL }
        val all = nodes.map { it.project }
        NewProjectDialog(
            ProjectTree.pathOf(parent, all),
            { naming = null },
            taken = { name -> takenMessage(name, parent, all, except = null) },
            serverError = creating.error
        ) { name ->
            parent?.let(recent.picked)
            creating.waiting = true
            catalog.onEvent(CatalogEvent.Run(CatalogAction.CreateProject(name, parentId = parent)))
        }
    }
}

private const val TOP_LEVEL = "<top>"

/** Name a new project; [parentPath] (null for top level) is said in the title so its place is never a surprise. */
@Composable
internal fun NewProjectDialog(
    parentPath: String?,
    onDismiss: () -> Unit,
    taken: @Composable (String) -> String? = { null },
    serverError: String? = null,
    onSave: (String) -> Unit
) {
    NameDialog(
        title = parentPath?.let { stringResource(R.string.projects_new_inside, it) }
            ?: stringResource(R.string.projects_new_title),
        label = stringResource(R.string.project_name_label),
        initial = "",
        onSave = onSave,
        onDismiss = onDismiss,
        maxLength = ProjectTree.MAX_NAME,
        taken = taken,
        serverError = serverError
    )
}

/** The server's wording for a clash, checked here first so the request is not sent at all. */
@Composable
internal fun takenMessage(name: String, parentId: String?, projects: List<ProjectSummary>, except: String?): String? =
    ProjectTree.siblingNamed(name, parentId, projects, except)?.let {
        stringResource(R.string.project_name_taken, it.name)
    }

/** Archived projects at the end of the list, each with Restore (Undo in the toast archives it again). */
internal fun LazyListScope.archivedRows(
    archived: List<ProjectSummary>,
    available: Boolean,
    onCatalog: (CatalogEvent) -> Unit
) {
    if (archived.isEmpty()) return
    item(key = "archived-title", contentType = "section") {
        SectionHeader(stringResource(R.string.projects_archived), count = archived.size.toString())
    }
    items(archived.size, key = { "archived:${archived[it].id}" }, contentType = { "archived" }) { index ->
        val project = archived[index]
        Row(
            Modifier.fillMaxWidth().padding(horizontal = Spacing.lg),
            verticalAlignment = Alignment.CenterVertically
        ) {
            AppText(project.name, Modifier.weight(1f), style = AppTheme.type.body, color = AppTheme.colors.ink2)
            Guarded(available, { onCatalog(CatalogEvent.TappedUnavailable) }) {
                val label = stringResource(R.string.project_restore_a11y, project.name)
                AppButton(
                    stringResource(R.string.project_restore),
                    { onCatalog(CatalogEvent.Run(CatalogAction.UnarchiveProject(project.id, project.name))) },
                    modifier = Modifier.semantics { contentDescription = label },
                    style = ButtonStyle.LINK,
                    enabled = available
                )
            }
        }
    }
}

internal fun LazyListScope.projectRows(
    projects: List<ProjectSummary>,
    available: Boolean,
    onCatalog: (CatalogEvent) -> Unit,
    onCreate: () -> Unit,
    starred: Set<String> = emptySet(),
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
        val next = node.project.nextDue
        // How late the next task is comes first; its title last, the one part that may be cut.
        val due = next?.let { dueWords(it.daysOverdue, it.dueAt, rowWords()) }
        val meta = listOfNotNull(
            node.project.openTasks?.let { pluralStringResource(R.plurals.project_open_tasks, it, it) },
            next?.let { stringResource(R.string.project_next_due, Markdown.plainTitle(it.title)) }
        )
        // The star sits after the row, where a thumb reaches it, and puts the project in the Menu.
        Row(Modifier.padding(end = Spacing.sm), verticalAlignment = Alignment.CenterVertically) {
            ListRow(
                // A folder, not the open ring, so a project never reads as an unchecked task; nesting by indent.
                RowContent(
                    node.project.name,
                    ItemStatus.OPEN,
                    meta = meta,
                    due = due,
                    speakable = (listOf(node.path) + listOfNotNull(due) + meta).joinToString(", "),
                    iconRes = R.drawable.ic_projects
                ),
                { onOpen(node.project.id) },
                Modifier.weight(1f).padding(start = Spacing.md + Spacing.xl * node.depth),
                selected = node.project.id == LocalOpenItem.current
            )
            StarToggle(node.project, node.project.id in starred, available, onCatalog)
        }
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
    modifier: Modifier = Modifier,
    selecting: TaskSelecting? = null
) {
    val catalogState by catalog.state.collectAsStateWithLifecycle()
    var dialog by rememberSaveable { mutableStateOf(ProjectDialog.NONE) }
    var menuOpen by rememberSaveable { mutableStateOf(false) }
    val resource by viewModel.state.collectAsStateWithLifecycle()
    val current = (resource as? ResourceState.Content)?.value
    val notice = catalogState.notice
    // The catalog's notice is shared with the Projects list: a toast already showing when this page opened (say, the
    // Undo of another project's archive) is not about this page.
    val noticeOnArrival = remember { notice?.id }
    LaunchedEffect(notice?.id, current?.id) {
        when (projectNoticeHere(notice, current?.id ?: return@LaunchedEffect, noticeOnArrival)) {
            ProjectNoticeEffect.CLOSE -> onBack()
            ProjectNoticeEffect.REFRESH -> viewModel.refreshNow()
            null -> Unit
        }
    }
    // The name is the title, with its path ("Payments / Ledger") above it, so a sub-project is never mistaken.
    val crumb = { project: ProjectDetail ->
        ProjectTree.label(ProjectTree.ancestors(project.id, projects).map { it.name }).ifBlank { null }
    }
    WithTaskSelection(selecting, viewModel, ProjectDetail::tasks, modifier) { selection ->
        ResourceRoute(
            viewModel,
            current?.name ?: stringResource(R.string.project_title),
            onBack = onBack,
            subtitle = crumb,
            headerEnd = current?.takeUnless { it.archived }?.let {
                { ProjectMenuButton { menuOpen = true } }
            },
            headerFrame = selection.headerFrame()
        ) { project ->
            if (project.archived) {
                archivedProject(project, catalogState.available, catalog::onEvent)
            } else {
                projectHeader(project)
                projectUpdates(project)
                projectTasks(project, onOpenItem, selection)
                projectNotes(project, onOpenItem)
            }
        }
        Box(Modifier.fillMaxSize()) { CatalogToast(notice, catalog::onEvent, Modifier.align(Alignment.BottomCenter)) }
    }
    ProjectMenu(menuOpen, catalogState.available, { catalog.onEvent(CatalogEvent.TappedUnavailable) }, {
        menuOpen = false
    }) { dialog = it }
    if (current != null) {
        ProjectDialogs(current, projects, dialog, { dialog = ProjectDialog.NONE }, catalog::onEvent, notice)
    }
}

/** Its items are hidden everywhere while archived, so figures would all read 0: one notice with Restore instead. */
internal fun LazyListScope.archivedProject(
    project: ProjectDetail,
    available: Boolean,
    onEvent: (CatalogEvent) -> Unit
) {
    item(key = "archived", contentType = "notice") {
        Column(Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.md)) {
            AppText(project.name, Modifier.asHeading(), style = AppTheme.type.sectionTitle)
            AppText(
                stringResource(R.string.project_archived_hidden),
                Modifier.padding(vertical = Spacing.sm),
                style = AppTheme.type.body,
                color = AppTheme.colors.ink2
            )
            Guarded(available, { onEvent(CatalogEvent.TappedUnavailable) }) {
                AppButton(
                    stringResource(R.string.project_restore),
                    { onEvent(CatalogEvent.Run(CatalogAction.UnarchiveProject(project.id, project.name))) },
                    enabled = available
                )
            }
        }
    }
}

internal enum class ProjectDialog { NONE, RENAME, TARGET, ARCHIVE, MOVE, NEW_INSIDE }

/** The header's ⋮; its sheet, [ProjectMenu], is drawn outside the list, since a list row has no height to fill. */
@Composable
internal fun ProjectMenuButton(onOpen: () -> Unit) {
    HeaderIconButton(R.drawable.ic_more, stringResource(R.string.project_actions), onOpen)
}

/** Rename, Set target, Move, New sub-project and Archive behind one ⋮ in the header, so the tasks start high. */
@Composable
internal fun ProjectMenu(
    visible: Boolean,
    available: Boolean,
    onUnavailable: () -> Unit,
    close: () -> Unit,
    open: (ProjectDialog) -> Unit
) {
    BottomSheet(visible = visible, onDismiss = close) {
        listOf(
            ProjectDialog.RENAME to R.string.action_rename,
            ProjectDialog.TARGET to R.string.project_set_target,
            ProjectDialog.MOVE to R.string.project_move,
            ProjectDialog.NEW_INSIDE to R.string.project_new_inside,
            ProjectDialog.ARCHIVE to R.string.action_archive
        ).forEach { (dialog, label) ->
            Guarded(available, onUnavailable) {
                MenuItem(stringResource(label), null, {
                    close()
                    open(dialog)
                })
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
    onEvent: (CatalogEvent) -> Unit,
    notice: CatalogNotice?
) {
    val recent = LocalRecentProjects.current
    // Each dialog stays open until its action ends, so a same-name refusal is shown where the name was typed.
    val pending = rememberPendingCatalog(notice, onEvent, close)
    LaunchedEffect(dialog) { pending.error = null }
    val parent = projects.firstOrNull { it.id == project.id }?.parentId
    var pendingClash by remember(dialog) { mutableStateOf<String?>(null) }
    when (dialog) {
        ProjectDialog.NONE -> Unit
        ProjectDialog.MOVE -> ProjectPicker(
            visible = true,
            title = stringResource(R.string.project_move_title),
            nodes = ProjectTree.moveTargets(project.id, projects),
            recentIds = recent.ids,
            onPick = { target ->
                val clash = ProjectTree.siblingNamed(project.name, target, projects, except = project.id)
                if (clash != null) {
                    pending.error = null
                    pendingClash = clash.name
                } else {
                    pendingClash = null
                    target?.let(recent.picked)
                    pending.waiting = true
                    onEvent(CatalogEvent.Run(CatalogAction.MoveProject(project.id, target)))
                }
            },
            onDismiss = close,
            noneLabel = stringResource(R.string.project_top_level),
            error = pendingClash?.let { stringResource(R.string.project_name_taken, it) } ?: pending.error
        )
        ProjectDialog.NEW_INSIDE -> NewProjectDialog(
            ProjectTree.pathOf(project.id, projects) ?: project.name,
            close,
            taken = { name -> takenMessage(name, project.id, projects, except = null) },
            serverError = pending.error
        ) {
            pending.waiting = true
            onEvent(CatalogEvent.Run(CatalogAction.CreateProject(it, parentId = project.id)))
        }
        ProjectDialog.RENAME -> NameDialog(
            title = stringResource(R.string.project_rename_title),
            label = stringResource(R.string.project_name_label),
            initial = project.name,
            onSave = { name ->
                pending.waiting = true
                onEvent(CatalogEvent.Run(CatalogAction.RenameProject(project.id, name)))
            },
            onDismiss = close,
            maxLength = ProjectTree.MAX_NAME,
            taken = { name -> takenMessage(name, parent, projects, except = project.id) },
            serverError = pending.error
        )
        ProjectDialog.TARGET -> TargetDialog(project, close, onEvent)
        ProjectDialog.ARCHIVE -> ConfirmDialog(
            // "Archive Home with 6 open tasks?", as on the web, and what then happens to them.
            title = (project.total - project.done).takeIf { it > 0 }?.let { open ->
                pluralStringResource(R.plurals.project_archive_with_open, open, project.name, open)
            } ?: stringResource(R.string.project_archive_named, project.name),
            message = stringResource(R.string.project_archive_message),
            confirmLabel = stringResource(R.string.action_archive),
            onConfirm = {
                close()
                onEvent(CatalogEvent.Run(CatalogAction.ArchiveProject(project.id, project.name)))
            },
            onDismiss = close,
            cancelLabel = stringResource(R.string.action_cancel)
        )
    }
}

private fun LazyListScope.projectHeader(project: ProjectDetail) {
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
        project.health?.let { FieldRow(stringResource(R.string.project_health), healthText(it)) }
        if (project.overdue > 0) FieldRow(stringResource(R.string.tasks_tab_overdue), project.overdue.toString())
        if (project.waiting > 0) FieldRow(stringResource(R.string.tasks_tab_waiting), project.waiting.toString())
        project.targetAt?.let { target ->
            FieldRow(stringResource(R.string.project_target), targetText(target, project.daysToTarget))
        }
    }
}

/** A project's target is a day, as the web writes it: "Sat 30 Jan (45 days left)", "(today)", "(3 days past)". */
@Composable
internal fun targetText(targetAt: String, days: Int?): String {
    val day = dueDay(targetAt, LocalServerZone.current)?.let { dayText(it) } ?: dateTime(targetAt)
    val distance = when {
        days == null -> null
        days > 0 -> pluralStringResource(R.plurals.project_days_to_target, days, days)
        days == 0 -> stringResource(R.string.project_target_today)
        else -> pluralStringResource(R.plurals.project_days_past_target, -days, -days)
    }
    return distance?.let { "$day ($it)" } ?: day
}

/** The web's words for a health ("Off track"); a value this build does not know is shown as sent. */
internal fun healthLabel(wire: String): Int? = when (wire) {
    "on_track" -> R.string.project_health_on_track
    "at_risk" -> R.string.project_health_at_risk
    "off_track" -> R.string.project_health_off_track
    else -> null
}

@Composable
private fun healthText(wire: String): String = healthLabel(wire)?.let { stringResource(it) } ?: wire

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
                    update.health?.let { healthText(it) },
                    dateTime(update.createdAt)
                ).joinToString(" · ")
            )
        }
    }
}

internal fun LazyListScope.projectTasks(
    project: ProjectDetail,
    onOpenItem: (String) -> Unit,
    selection: RowSelection?
) {
    item(key = "tasks-title") {
        SectionHeader(stringResource(R.string.nav_tasks), count = project.tasks.size.toString())
    }
    if (project.tasks.isEmpty()) item(key = "tasks-empty") { MutedText(stringResource(R.string.project_no_tasks)) }
    items(project.tasks.size, key = { "task:${project.tasks[it].id}" }, contentType = { "task" }) { index ->
        // The page is the project, so its rows leave the name out.
        SelectableTaskRow(project.tasks[index], selection, onOpenItem, showProject = false)
    }
}

private fun LazyListScope.projectNotes(project: ProjectDetail, onOpenItem: (String) -> Unit) {
    if (project.notes.isEmpty()) return
    item(key = "notes-title") {
        SectionHeader(stringResource(R.string.nav_notes), count = project.notes.size.toString())
    }
    items(project.notes.size, key = { "note:${project.notes[it].id}" }, contentType = { "note" }) { index ->
        NoteRow(project.notes[index], onClick = { onOpenItem(project.notes[index].id) }, lane = true)
    }
}

/** The target as a date or words ("end of next month") the server reads, as on the web; Clear when one is set. */
@Composable
private fun TargetDialog(project: ProjectDetail, close: () -> Unit, onEvent: (CatalogEvent) -> Unit) {
    val current = project.targetAt?.let { dueDay(it, LocalServerZone.current)?.toString() ?: it.take(DAY_LENGTH) }
    fun run(target: String?) {
        close()
        onEvent(CatalogEvent.Run(CatalogAction.SetProjectTarget(project.id, project.name, target)))
    }
    NameDialog(
        title = stringResource(R.string.project_set_target),
        label = stringResource(R.string.project_target_label),
        initial = current.orEmpty(),
        onSave = { run(it) },
        onDismiss = close,
        extra = {
            if (current != null) {
                AppButton(stringResource(R.string.project_target_clear), { run(null) }, style = ButtonStyle.QUIET)
            }
        }
    )
}

private const val DAY_LENGTH = 10

/** What a catalog notice does to an open project page. */
internal enum class ProjectNoticeEffect { CLOSE, REFRESH }

/**
 * The page closes when the server archived this project and reads it again when it was restored; a notice about
 * another project, a failure, or one older than the page ([seenOnArrival]) does nothing.
 */
internal fun projectNoticeHere(notice: CatalogNotice?, projectId: String, seenOnArrival: Long?): ProjectNoticeEffect? {
    if (notice !is CatalogNotice.Done || notice.id == seenOnArrival) return null
    return when (val action = notice.action) {
        is CatalogAction.ArchiveProject -> ProjectNoticeEffect.CLOSE.takeIf { action.projectId == projectId }
        is CatalogAction.UnarchiveProject -> ProjectNoticeEffect.REFRESH.takeIf { action.projectId == projectId }
        else -> null
    }
}
