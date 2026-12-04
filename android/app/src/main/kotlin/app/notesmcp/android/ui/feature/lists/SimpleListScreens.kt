package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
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
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.format.ChangeGroups
import app.notesmcp.android.domain.format.ChangeLine
import app.notesmcp.android.domain.model.AgentKey
import app.notesmcp.android.domain.model.AgentRule
import app.notesmcp.android.domain.model.AgentsOverview
import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.domain.model.KeyScope
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.domain.model.SourceSummary
import app.notesmcp.android.domain.model.TagSummary
import app.notesmcp.android.ui.common.ChangeRow
import app.notesmcp.android.ui.common.FieldRow
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.HeaderIconButton
import app.notesmcp.android.ui.common.LocalServerZone
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.NoteRow
import app.notesmcp.android.ui.common.RepeatedChangeRow
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.dateTime
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ConfirmDialog
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.components.SwitchRow
import app.notesmcp.android.ui.designsystem.components.sourceName
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.feature.projects.CatalogActionsViewModel
import app.notesmcp.android.ui.feature.projects.CatalogEvent
import app.notesmcp.android.ui.feature.projects.CatalogToast
import app.notesmcp.android.ui.feature.projects.CatalogUiState
import app.notesmcp.android.ui.feature.projects.NameDialog
import app.notesmcp.android.ui.feature.tasks.BatchActionsViewModel
import app.notesmcp.android.ui.feature.tasks.BatchEvent
import app.notesmcp.android.ui.feature.tasks.BatchNotice
import app.notesmcp.android.ui.feature.tasks.BatchToast
import java.time.ZoneId

/** Tags with how many items use each. Tapping one opens Tasks filtered to that tag. */
@Composable
fun TagsRoute(
    viewModel: ResourceViewModel<List<TagSummary>>,
    catalog: CatalogActionsViewModel,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    val catalogState by catalog.state.collectAsStateWithLifecycle()
    var managing by rememberSaveable { mutableStateOf<String?>(null) }
    var dialog by rememberSaveable { mutableStateOf(TagDialog.NONE) }
    Box(modifier) {
        ResourceRoute(viewModel, stringResource(R.string.tags_title)) { tags ->
            val newButton: @Composable () -> Unit = {
                Guarded(catalogState.available, { catalog.onEvent(CatalogEvent.TappedUnavailable) }) {
                    AppButton(
                        stringResource(R.string.tags_new),
                        { dialog = TagDialog.CREATE },
                        Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
                        enabled = catalogState.available
                    )
                }
            }
            tagRows(tags, newButton, onOpen) { managing = it }
        }
        TagMenu(managing, catalogState, catalog::onEvent, { managing = null }) { dialog = it }
        CatalogToast(catalogState.notice, catalog::onEvent, Modifier.align(Alignment.BottomCenter))
    }
    if (dialog == TagDialog.CREATE) {
        NameDialog(
            stringResource(R.string.tags_new_title),
            stringResource(R.string.tag_name_label),
            "",
            onSave = { name ->
                dialog = TagDialog.NONE
                catalog.onEvent(CatalogEvent.Run(CatalogAction.CreateTag(name)))
            },
            onDismiss = { dialog = TagDialog.NONE }
        )
    }
    TagDialogs(managing, dialog, {
        dialog = TagDialog.NONE
        managing = null
    }, catalog::onEvent)
}

/** Every row key carries a prefix, so a tag named like a fixed row ("new", "footer") cannot collide with it. */
internal fun LazyListScope.tagRows(
    tags: List<TagSummary>,
    newButton: @Composable () -> Unit,
    onOpen: (String) -> Unit,
    onManage: (String) -> Unit
) {
    item(key = "new", contentType = "actions") { newButton() }
    if (tags.isEmpty()) item(key = "empty") { EmptyState(stringResource(R.string.tags_empty)) }
    items(tags.size, key = { "tag:${tags[it].name}" }, contentType = { "tag" }) { index ->
        val tag = tags[index]
        ListRow(
            RowContent("#${tag.name}", ItemStatus.NOTE, listOf(tag.itemCount.toString())),
            { onOpen(tag.name) },
            Modifier.padding(horizontal = Spacing.md),
            onLongClick = { onManage(tag.name) }
        )
    }
}

private enum class TagDialog { NONE, CREATE, RENAME, MERGE, DELETE }

@Composable
private fun TagMenu(
    tag: String?,
    state: CatalogUiState,
    onEvent: (CatalogEvent) -> Unit,
    close: () -> Unit,
    open: (TagDialog) -> Unit
) {
    val explain = { onEvent(CatalogEvent.TappedUnavailable) }
    val choose = { which: TagDialog ->
        if (state.available) open(which) else explain()
    }
    BottomSheet(visible = tag != null && !state.busy, onDismiss = close) {
        AppText("#${tag.orEmpty()}", style = AppTheme.type.dialogTitle)
        Guarded(state.available, explain) {
            AppButton(stringResource(R.string.action_rename), {
                choose(TagDialog.RENAME)
            }, Modifier.fillMaxWidth(), ButtonStyle.QUIET, state.available, fillWidth = true)
        }
        Guarded(state.available, explain) {
            AppButton(stringResource(R.string.tag_merge), {
                choose(TagDialog.MERGE)
            }, Modifier.fillMaxWidth(), ButtonStyle.QUIET, state.available, fillWidth = true)
        }
        Guarded(state.available, explain) {
            AppButton(stringResource(R.string.tag_delete), {
                choose(TagDialog.DELETE)
            }, Modifier.fillMaxWidth(), ButtonStyle.DANGER, state.available, fillWidth = true)
        }
    }
}

@Composable
private fun TagDialogs(tag: String?, dialog: TagDialog, close: () -> Unit, onEvent: (CatalogEvent) -> Unit) {
    if (tag == null) return
    when (dialog) {
        TagDialog.NONE, TagDialog.CREATE -> Unit
        TagDialog.RENAME -> NameDialog(
            stringResource(R.string.tag_rename_title),
            stringResource(R.string.tag_name_label),
            tag,
            onSave = { name ->
                close()
                onEvent(CatalogEvent.Run(CatalogAction.RenameTag(tag, name)))
            },
            onDismiss = close
        )
        TagDialog.MERGE -> NameDialog(
            stringResource(R.string.tag_merge_title, tag),
            stringResource(R.string.tag_merge_label),
            "",
            onSave = { into ->
                close()
                onEvent(CatalogEvent.Run(CatalogAction.MergeTag(tag, into)))
            },
            onDismiss = close
        )
        TagDialog.DELETE -> ConfirmDialog(
            title = stringResource(R.string.tag_delete_title, tag),
            message = stringResource(R.string.tag_delete_message),
            confirmLabel = stringResource(R.string.tag_delete),
            onConfirm = {
                close()
                onEvent(CatalogEvent.Run(CatalogAction.DeleteTag(tag)))
            },
            onDismiss = close,
            cancelLabel = stringResource(R.string.action_cancel),
            danger = true
        )
    }
}

/** Where items come from and whether each source is healthy. Words as well as colour for the state. */
@Composable
fun SourcesRoute(
    viewModel: ResourceViewModel<List<SourceSummary>>,
    catalog: CatalogActionsViewModel,
    modifier: Modifier = Modifier
) {
    val catalogState by catalog.state.collectAsStateWithLifecycle()
    val onCatalog = catalog::onEvent
    Box(modifier) {
        ResourceRoute(viewModel, stringResource(R.string.sources_title)) { sources ->
            sourceRows(sources, catalogState, onCatalog)
        }
        CatalogToast(catalogState.notice, onCatalog, Modifier.align(Alignment.BottomCenter))
    }
}

internal fun LazyListScope.sourceRows(
    sources: List<SourceSummary>,
    catalogState: CatalogUiState,
    onCatalog: (CatalogEvent) -> Unit
) {
    val explain = { onCatalog(CatalogEvent.TappedAdminOnly) }
    item(key = "sync-all", contentType = "actions") {
        Guarded(catalogState.adminAvailable, explain) {
            AppButton(
                stringResource(R.string.sources_sync_all),
                { onCatalog(CatalogEvent.Run(CatalogAction.SyncAll)) },
                Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
                enabled = catalogState.adminAvailable
            )
        }
    }
    items(sources.size, key = { "source:${sources[it].name}" }, contentType = { "source" }) { index ->
        SourceRow(sources[index], catalogState, onCatalog)
    }
}

/** A source and its Sync now on one line, so the action sits with the status it changes. */
@Composable
private fun SourceRow(source: SourceSummary, catalogState: CatalogUiState, onCatalog: (CatalogEvent) -> Unit) {
    val state = sourceState(source)
    Row(Modifier.fillMaxWidth().padding(end = Spacing.md), verticalAlignment = Alignment.CenterVertically) {
        ListRow(
            RowContent(
                title = sourceName(source.name),
                status = if (state.ok) ItemStatus.DONE else ItemStatus.OVERDUE,
                meta = listOfNotNull(
                    state.count?.let { stringResource(state.label, it) } ?: stringResource(state.label),
                    stringResource(R.string.sources_items, source.itemsTotal),
                    source.error
                )
            ),
            onClick = {},
            modifier = Modifier.weight(1f).padding(start = Spacing.md)
        )
        if (source.isRemote) {
            Guarded(catalogState.adminAvailable, { onCatalog(CatalogEvent.TappedAdminOnly) }) {
                AppButton(
                    stringResource(R.string.sources_sync_now),
                    { onCatalog(CatalogEvent.Run(CatalogAction.SyncSource(source.name))) },
                    style = ButtonStyle.QUIET,
                    enabled = catalogState.adminAvailable
                )
            }
        }
    }
}

private data class SourceState(val ok: Boolean, val label: Int, val count: Int? = null)

private const val SECS_PER_MINUTE = 60L
private const val MINUTES_PER_HOUR = 60L
private const val HOURS_PER_DAY = 24L

/** How a healthy remote source says when it last synced: a string resource and the number it needs, if any. */
internal fun syncedLabel(ageSecs: Long?): Pair<Int, Int?> {
    if (ageSecs == null) return R.string.sources_synced to null
    val minutes = ageSecs / SECS_PER_MINUTE
    val hours = minutes / MINUTES_PER_HOUR
    return when {
        minutes < 1 -> R.string.sources_synced_now to null
        hours < 1 -> R.string.sources_synced_minutes to minutes.toInt()
        hours < HOURS_PER_DAY -> R.string.sources_synced_hours to hours.toInt()
        else -> R.string.sources_synced_days to (hours / HOURS_PER_DAY).toInt()
    }
}

private fun sourceState(source: SourceSummary): SourceState {
    val synced = syncedLabel(source.lastSyncAgeSecs)
    return when {
        source.unconfigured -> SourceState(false, R.string.sources_needs_setup)
        source.health == "red" || source.error != null -> SourceState(false, R.string.sources_failing)
        source.health == "amber" || source.health == "yellow" -> SourceState(false, R.string.sources_stale)
        source.health == "grey" -> SourceState(false, R.string.sources_not_synced_yet)
        !source.isRemote -> SourceState(true, R.string.sources_local)
        else -> SourceState(true, synced.first, synced.second)
    }
}

@Composable
fun ArchiveRoute(
    viewModel: ResourceViewModel<List<NoteSummary>>,
    catalog: CatalogActionsViewModel,
    batch: BatchActionsViewModel,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    val state by catalog.state.collectAsStateWithLifecycle()
    val batchState by batch.state.collectAsStateWithLifecycle()
    val resource by viewModel.state.collectAsStateWithLifecycle()
    val items = (resource as? ResourceState.Content)?.value.orEmpty()
    var confirming by rememberSaveable { mutableStateOf<String?>(null) }
    var menuFor by rememberSaveable { mutableStateOf<String?>(null) }
    // A restore (or its Undo) changes what is archived, so the list is read again.
    LaunchedEffect(batchState.notice?.id) { if (batchState.notice is BatchNotice.Done) viewModel.refreshNow() }
    Box(modifier) {
        ResourceRoute(viewModel, stringResource(R.string.archive_title)) { archived ->
            archiveRows(archived, state, catalog::onEvent, onOpen, askDelete = { confirming = it }) { menuFor = it }
        }
        CatalogToast(state.notice, catalog::onEvent, Modifier.align(Alignment.BottomCenter))
        BatchToast(batchState.notice, batch::onEvent, Modifier.align(Alignment.BottomCenter))
        ArchiveRowMenu(items.firstOrNull { it.id == menuFor }, { menuFor = null }, onRestore = { note ->
            menuFor = null
            batch.onEvent(BatchEvent.RunOn(note.id, ItemAction.Restore, note.title))
        }, onDelete = { note ->
            menuFor = null
            confirming = note.id
        })
    }
    confirming?.let { target -> DeleteDialog(target, items.size, catalog, onClose = { confirming = null }) }
}

/** Delete for good asks first; emptying the archive says how many items go. Neither can be undone. */
@Composable
private fun DeleteDialog(target: String, count: Int, catalog: CatalogActionsViewModel, onClose: () -> Unit) {
    val all = target == ALL_ARCHIVED
    ConfirmDialog(
        title = stringResource(if (all) R.string.archive_empty_title else R.string.archive_delete_title),
        message = if (all) {
            pluralStringResource(R.plurals.archive_empty_message, count, count)
        } else {
            stringResource(R.string.archive_delete_message)
        },
        confirmLabel = stringResource(R.string.archive_delete_confirm),
        onConfirm = {
            onClose()
            val action = if (all) CatalogAction.EmptyArchive else CatalogAction.DeleteForever(listOf(target))
            catalog.onEvent(CatalogEvent.Run(action))
        },
        onDismiss = onClose,
        cancelLabel = stringResource(R.string.action_cancel),
        danger = true
    )
}

/** The row menu: Restore (with Undo in its toast) and Delete for good (asks first). */
@Composable
private fun ArchiveRowMenu(
    note: NoteSummary?,
    onClose: () -> Unit,
    onRestore: (NoteSummary) -> Unit,
    onDelete: (NoteSummary) -> Unit
) {
    BottomSheet(visible = note != null, onDismiss = onClose) {
        if (note != null) {
            AppText(note.title, style = AppTheme.type.dialogTitle, maxLines = 2)
            AppButton(
                stringResource(R.string.archive_restore),
                { onRestore(note) },
                Modifier.fillMaxWidth(),
                style = ButtonStyle.QUIET,
                fillWidth = true
            )
            AppButton(
                stringResource(R.string.archive_delete_confirm),
                { onDelete(note) },
                Modifier.fillMaxWidth(),
                style = ButtonStyle.DANGER,
                fillWidth = true
            )
        }
    }
}

private const val ALL_ARCHIVED = "*"

internal fun LazyListScope.archiveRows(
    items: List<NoteSummary>,
    state: CatalogUiState,
    onCatalog: (CatalogEvent) -> Unit,
    onOpen: (String) -> Unit,
    askDelete: (String) -> Unit,
    openMenu: (String) -> Unit = {}
) {
    val explain = { onCatalog(CatalogEvent.TappedAdminOnly) }
    if (items.isEmpty()) item(key = "empty") { EmptyState(stringResource(R.string.archive_empty)) }
    if (items.isNotEmpty()) {
        item(key = "empty-all", contentType = "actions") {
            Guarded(state.adminAvailable, explain) {
                AppButton(
                    stringResource(R.string.archive_empty_title),
                    { askDelete(ALL_ARCHIVED) },
                    Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
                    style = ButtonStyle.DANGER,
                    enabled = state.adminAvailable
                )
            }
        }
    }
    items(items.size, key = { "archived:${items[it].id}" }, contentType = { "archived" }) { index ->
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            NoteRow(items[index], onClick = { onOpen(items[index].id) }, modifier = Modifier.weight(1f))
            HeaderIconButton(
                R.drawable.ic_more,
                stringResource(R.string.archive_row_menu, items[index].title),
                { openMenu(items[index].id) },
                Modifier.padding(end = Spacing.sm)
            )
        }
    }
}

@Composable
fun ActivityRoute(
    viewModel: ResourceViewModel<List<ChangeEntry>>,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    val zone = LocalServerZone.current ?: ZoneId.systemDefault()
    ResourceRoute(viewModel, stringResource(R.string.activity_title), modifier) { events ->
        // Activity cannot undo anything, but a change still waiting for review stays on its own line.
        activityRows(ChangeGroups.group(events, zone) { it.review == REVIEW_PENDING }, onOpen)
    }
}

private const val REVIEW_PENDING = "pending"

internal fun LazyListScope.activityRows(lines: List<ChangeLine>, onOpen: (String) -> Unit) {
    if (lines.isEmpty()) item(key = "empty") { EmptyState(stringResource(R.string.activity_empty)) }
    items(
        lines.size,
        key = { index ->
            when (val line = lines[index]) {
                is ChangeLine.Single -> "event:${line.first.id}"
                is ChangeLine.Repeated -> "events:${line.first.id}"
            }
        },
        contentType = { index -> if (lines[index] is ChangeLine.Single) "event" else "events" }
    ) { index ->
        when (val line = lines[index]) {
            is ChangeLine.Single -> ChangeRow(line.first, onClick = { onOpen(line.first.itemId) })
            is ChangeLine.Repeated -> RepeatedChangeRow(line)
        }
    }
}

/** Which keys have connected, what each may do, and the rules that hold agent changes for review. */
@Composable
fun AgentsRoute(
    viewModel: ResourceViewModel<AgentsOverview>,
    catalog: CatalogActionsViewModel,
    modifier: Modifier = Modifier
) {
    val catalogState by catalog.state.collectAsStateWithLifecycle()
    Box(modifier) {
        ResourceRoute(viewModel, stringResource(R.string.agents_title)) { overview ->
            agentContent(overview, catalogState, catalog::onEvent)
        }
        CatalogToast(catalogState.notice, catalog::onEvent, Modifier.align(Alignment.BottomCenter))
    }
}

internal fun LazyListScope.agentContent(
    overview: AgentsOverview,
    catalogState: CatalogUiState,
    onCatalog: (CatalogEvent) -> Unit
) {
    run {
        item(key = "summary") {
            FieldRow(stringResource(R.string.agents_pending), overview.pendingReview.toString())
            FieldRow(stringResource(R.string.agents_changes_week), overview.changesWeek.toString())
        }
        item(key = "keys-title") {
            SectionHeader(stringResource(R.string.agents_keys), count = overview.keys.size.toString())
        }
        items(overview.keys.size, key = { "key:${overview.keys[it].prefix}" }, contentType = { "key" }) { index ->
            AgentKeyRow(overview.keys[index])
        }
        item(key = "rules-title") { SectionHeader(stringResource(R.string.agents_rules)) }
        items(overview.rules.size, key = { "rule:${overview.rules[it].rule}" }, contentType = { "rule" }) { index ->
            val rule = overview.rules[index]
            RuleRow(rule, catalogState, onCatalog)
        }
    }
}

private fun KeyScope?.label(): Int = when (this) {
    KeyScope.READ -> R.string.settings_scope_read
    KeyScope.WRITE -> R.string.settings_scope_write
    KeyScope.ADMIN -> R.string.settings_scope_admin
    null -> R.string.settings_scope_unknown
}

/** A review rule as one 56 dp switch row. Only an admin key can change it; others see it dimmed and are told why. */
@Composable
private fun RuleRow(rule: AgentRule, state: CatalogUiState, onCatalog: (CatalogEvent) -> Unit) {
    Guarded(state.adminAvailable, { onCatalog(CatalogEvent.TappedAdminOnly) }) {
        SwitchRow(
            label = rule.label,
            checked = rule.enabled,
            onCheckedChange = { onCatalog(CatalogEvent.Run(CatalogAction.SetRule(rule.rule, it))) },
            modifier = Modifier.padding(horizontal = Spacing.lg),
            enabled = state.adminAvailable
        )
    }
}

@Composable
private fun AgentKeyRow(key: AgentKey) {
    Column(
        Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.sm),
        verticalArrangement = Arrangement.spacedBy(Spacing.xs)
    ) {
        Row(horizontalArrangement = Arrangement.spacedBy(Spacing.md), verticalAlignment = Alignment.CenterVertically) {
            AppText(key.label.ifBlank { key.prefix }, modifier = Modifier.weight(1f), style = AppTheme.type.bodyStrong)
            AppText(key.prefix, style = AppTheme.type.mono, color = AppTheme.colors.ink3)
        }
        MutedText(
            listOfNotNull(
                stringResource(key.scope.label()),
                stringResource(R.string.agents_changes, key.changesToday, key.changesWeek),
                key.lastUsedAt?.let { stringResource(R.string.agents_last_used, dateTime(it)) }
            ).joinToString(" · ")
        )
    }
}
