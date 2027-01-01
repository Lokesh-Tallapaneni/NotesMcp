package app.notesmcp.android.ui.feature.item

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.edit.DEFAULT_LINK_TYPE
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.format.Markdown
import app.notesmcp.android.domain.format.WikiLinks
import app.notesmcp.android.domain.model.ChangeInfo
import app.notesmcp.android.domain.model.ItemAttachment
import app.notesmcp.android.domain.model.ItemComment
import app.notesmcp.android.domain.model.ItemDetail
import app.notesmcp.android.domain.model.LinkInfo
import app.notesmcp.android.domain.model.ProjectSummary
import app.notesmcp.android.domain.model.RelatedItem
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.project.ProjectTree
import app.notesmcp.android.ui.common.AssigneeDialog
import app.notesmcp.android.ui.common.Checklist
import app.notesmcp.android.ui.common.CommentDialog
import app.notesmcp.android.ui.common.CommentThreadActions
import app.notesmcp.android.ui.common.FieldRow
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.ItemRefLinks
import app.notesmcp.android.ui.common.LocalItemRefs
import app.notesmcp.android.ui.common.LocalRecentProjects
import app.notesmcp.android.ui.common.LocalWikiLinks
import app.notesmcp.android.ui.common.MarkdownBlockView
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.ProjectPicker
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.WhileVisible
import app.notesmcp.android.ui.common.actorName
import app.notesmcp.android.ui.common.dateTime
import app.notesmcp.android.ui.common.dueDetail
import app.notesmcp.android.ui.common.isWebLink
import app.notesmcp.android.ui.common.labelRes
import app.notesmcp.android.ui.common.opLabel
import app.notesmcp.android.ui.common.titleStyle
import app.notesmcp.android.ui.common.toItemStatus
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.Chip
import app.notesmcp.android.ui.designsystem.components.ItemRef
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.LocalSourceCount
import app.notesmcp.android.ui.designsystem.components.LocalSources
import app.notesmcp.android.ui.designsystem.components.ProgressBar
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.components.SourceTag
import app.notesmcp.android.ui.designsystem.components.showsSourceTag
import app.notesmcp.android.ui.designsystem.components.sourceName
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.icons.StatusIcon
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.feature.projects.NameDialog
import app.notesmcp.android.ui.feature.search.SearchViewModel
import kotlinx.coroutines.launch

/** Opens an item (task or note) and everything around it: status, body, details, relations and links. */
@Composable
fun ItemRoute(
    viewModel: ResourceViewModel<ItemDetail>,
    actions: ItemActionsViewModel,
    history: ResourceViewModel<List<ChangeInfo>>,
    projects: ResourceViewModel<List<ProjectSummary>>,
    comments: ResourceViewModel<List<ItemComment>>,
    attachments: ResourceViewModel<List<ItemAttachment>>,
    search: SearchViewModel,
    clock: () -> ClockContext,
    onBack: () -> Unit,
    onOpenItem: (String) -> Unit,
    onOpenProject: (String) -> Unit,
    onOpenAttachment: (ItemAttachment) -> Unit = {},
    /** Opens the tasks with a tag (a tap on a tag chip). */
    onOpenTag: (String) -> Unit = {},
    modifier: Modifier = Modifier,
    /** Drawn at the end of the header: the steps through the list the item was opened from. */
    headerEnd: (@Composable () -> Unit)? = null
) {
    val actionState by actions.state.collectAsStateWithLifecycle()
    val resource by viewModel.state.collectAsStateWithLifecycle()
    var sheet by rememberSaveable { mutableStateOf(ItemSheet.NONE) }
    var editing by rememberSaveable { mutableStateOf<EditField?>(null) }
    // More › Edit opens the title where it is shown rather than a sheet.
    val openSheet = { next: ItemSheet ->
        if (next == ItemSheet.EDIT) {
            sheet = ItemSheet.NONE
            editing = EditField.TITLE
        } else {
            sheet = next
        }
    }
    val historyState by history.state.collectAsStateWithLifecycle()
    val commentState by comments.state.collectAsStateWithLifecycle()
    val projectState by projects.state.collectAsStateWithLifecycle()
    val attachmentState by attachments.state.collectAsStateWithLifecycle()
    WhileVisible(attachments) { attachments.keepFresh() }
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        if (uri != null) {
            scope.launch {
                when (val file = readPicked(context, uri)) {
                    is PickedFile.Ready -> actions.onEvent(
                        ItemActionsEvent.Run(ItemAction.AddAttachment(file.name, file.bytes))
                    )
                    PickedFile.TooBig -> actions.onEvent(ItemActionsEvent.ShowMessage(R.string.attachment_too_big))
                    PickedFile.Unreadable -> actions.onEvent(
                        ItemActionsEvent.ShowMessage(R.string.attachment_unreadable)
                    )
                }
            }
        }
    }
    val projectList = (projectState as? ResourceState.Content)?.value.orEmpty()
    WhileVisible(projects) { projects.keepFresh() }
    val detail = (resource as? ResourceState.Content)?.value
    WhileVisible(history) { history.keepFresh() }
    WhileVisible(comments) { comments.keepFresh() }
    var editingComment by remember { mutableStateOf<ItemComment?>(null) }
    val canAct = actionState.canWrite && actionState.online && !actionState.busy
    val extras = ItemExtras(
        history = (historyState as? ResourceState.Content)?.value.orEmpty(),
        comments = (commentState as? ResourceState.Content)?.value.orEmpty(),
        checklist = Checklist(
            available = canAct,
            onExplain = { actions.onEvent(ItemActionsEvent.TappedUnavailable) },
            onTick = { line, checked ->
                detail?.let { read ->
                    actions.onEvent(ItemActionsEvent.Run(ItemAction.TickBodyTask(line, checked, read.updatedAt)))
                }
            }
        ),
        relations = RelationEdits(
            removeLink = { id ->
                val type = detail?.links?.firstOrNull { it.id == id }?.type ?: DEFAULT_LINK_TYPE
                actions.onEvent(ItemActionsEvent.Run(ItemAction.RemoveLink(id, type)))
            },
            removeWait = { actions.onEvent(ItemActionsEvent.Run(ItemAction.RemoveWaitsOn(it))) },
            removeTag = { actions.onEvent(ItemActionsEvent.Run(ItemAction.RemoveTag(it))) }
        ),
        commentActions = CommentThreadActions(
            canWrite = canAct,
            onAdd = { sheet = ItemSheet.COMMENT },
            onEdit = { editingComment = it },
            onDelete = { it.id?.let { id -> actions.onEvent(ItemActionsEvent.Run(ItemAction.DeleteComment(id))) } },
            onExplain = { actions.onEvent(ItemActionsEvent.TappedUnavailable) }
        ),
        projectPath = ProjectTree.pathOf(detail?.projectId, projectList),
        // Free text on local tasks, as on the web; a synced assignee is shown but changed in its source.
        onAssign = { name: String? -> actions.onEvent(ItemActionsEvent.Run(ItemAction.SetAssignee(name))) }
            .takeIf { detail != null && detail.isTask && detail.source == "local" && !detail.archived },
        files = AttachmentEdits(
            list = (attachmentState as? ResourceState.Content)?.value.orEmpty(),
            onAttach = { picker.launch("*/*") },
            onDelete = { actions.onEvent(ItemActionsEvent.Run(ItemAction.DeleteAttachment(it))) },
            onOpen = onOpenAttachment
        ),
        onOpenTag = onOpenTag,
        edits = InlineEdits(
            editing = editing,
            // A synced item's words belong to its source, and an archived one is read until it is restored.
            available = canAct &&
                !actionState.providerItem &&
                detail != null &&
                !detail.archived &&
                !detail.placeholder,
            onStart = { editing = it },
            onCancel = { editing = null },
            onSave = {
                actions.onEvent(ItemActionsEvent.Run(it))
                editing = null
            }
        )
    )
    Box(modifier) {
        ResourceRoute(
            viewModel = viewModel,
            title = headerTitle(detail),
            onBack = onBack,
            // The item's own title below is the page's one 28 sp heading; "Task" or "Note" only labels it.
            titleStyle = AppTheme.type.sectionTitle,
            subtitle = { null },
            headerEnd = headerEnd,
            // The list ends at the keyboard, so bringing an open editor into view lifts Cancel and Save above it.
            modifier = Modifier.imePadding()
        ) { detail ->
            itemContent(detail, onOpenItem, onOpenProject, extras) {
                ItemActionBar(detail, actionState, actions::onEvent, onOpenSheet = openSheet)
            }
        }
        detail?.let {
            ItemActionSheets(it, actionState, clock(), sheet, openSheet, actions::onEvent)
            ItemPickers(it, sheet, search, { next -> sheet = next }, actions::onEvent)
            editingComment?.let { comment ->
                EditCommentDialog(it.projectId, comment, { editingComment = null }, actions::onEvent)
            }
            ProjectAndTagSheets(it, projectList, sheet, { next -> sheet = next }, actions::onEvent)
        }
        ActionToast(
            actionState.notice,
            Markdown.plainTitle(detail?.title.orEmpty()),
            actions::onEvent,
            Modifier.align(Alignment.BottomCenter)
        )
    }
}

@OptIn(ExperimentalFoundationApi::class)
fun LazyListScope.itemContent(
    detail: ItemDetail,
    onOpenItem: (String) -> Unit,
    onOpenProject: (String) -> Unit,
    extras: ItemExtras,
    actionBar: @Composable () -> Unit = {}
) {
    item(key = "headline", contentType = "headline") { Headline(detail, extras.edits) }
    // Pinned under the header once scrolled past, so Complete and Due stay in reach at the end of a long note.
    stickyHeader(key = "actions", contentType = "actions") {
        Box(Modifier.fillMaxWidth().background(AppTheme.colors.bg)) { actionBar() }
    }
    notes(detail, extras, onOpenItem)
    item(key = "details-title") { SectionHeader(stringResource(R.string.item_details)) }
    item(key = "details", contentType = "details") { Details(detail, onOpenProject, extras.projectPath, extras) }
    tagChips(detail, extras)
    progressRow(detail)
    related("children", R.string.item_subtasks, detail.children, onOpenItem)
    related("waits", R.string.item_waits_on, detail.waitsOn, onOpenItem, extras, extras.onRemoveWait)
    related("holds", R.string.item_holds_up, detail.holdsUp, onOpenItem)
    links("links", R.string.item_links, detail.links, onOpenItem, extras, extras.onRemoveLink)
    links("backlinks", R.string.item_linked_from, detail.backlinks, onOpenItem)
    filesAndComments(extras)
    historySection(extras.history)
    // History already starts with the last change; the line stands in only when History is not there.
    detail.lastChange?.takeIf { extras.history.isEmpty() }?.let { change ->
        item(key = "last-change") {
            MutedText(
                stringResource(
                    R.string.item_last_change,
                    actorName(change.actor, change.kind),
                    opLabel(change.op),
                    dateTime(change.at)
                )
            )
        }
    }
}

/**
 * The notes, block by block (a 500 KB body composed as one item froze the page for seconds). A tap on a block that
 * is not a link, a box or a button edits them in place; with none, "Add notes…" starts them. A cut-off body is
 * only read here, since saving it would drop the part that was not sent.
 */
private fun LazyListScope.notes(detail: ItemDetail, extras: ItemExtras, onOpenItem: (String) -> Unit) {
    val edits = extras.edits
    val editable = edits.available && !detail.bodyTruncated
    when {
        edits.editing == EditField.BODY -> item(key = "body-edit") { BodyEditor(detail, edits) }
        detail.body.isNotBlank() -> {
            items(detail.blocks.size, key = { "body:$it" }, contentType = { "block" }) { index ->
                val top = Modifier.padding(top = if (index == 0) Spacing.md else Spacing.sm)
                // #123 links only where the server named the item, and opens it whether or not it is saved here.
                val tapped = if (editable) {
                    top.editsOnTap(R.string.item_edit_notes) { edits.onStart(EditField.BODY) }
                } else {
                    top
                }
                // The server knows links by old titles and to items not saved here; the phone finds the rest.
                val otherLinks = LocalWikiLinks.current
                val wikiLinks = remember(detail.wikiLinks, otherLinks, onOpenItem) {
                    { title: String ->
                        WikiLinks.linkedItem(title, detail.wikiLinks)?.let(onOpenItem) ?: otherLinks?.invoke(title)
                        Unit
                    }
                }
                CompositionLocalProvider(
                    LocalItemRefs provides ItemRefLinks(detail.itemRefs, onOpenItem),
                    LocalWikiLinks provides wikiLinks
                ) {
                    MarkdownBlockView(detail.blocks[index], extras.checklist, tapped)
                }
            }
            if (detail.bodyTruncated) {
                item(key = "truncated") { MutedText(stringResource(R.string.item_body_truncated)) }
            }
        }
        editable -> item(key = "add-notes") {
            MutedText(
                stringResource(R.string.item_add_notes),
                Modifier.fillMaxWidth().editsOnTap(R.string.item_edit_notes) { edits.onStart(EditField.BODY) }
            )
        }
    }
}

/** A tap that opens a field for editing, with TalkBack's action named ("Edit notes") and the 48 dp minimum height. */
@Composable
private fun Modifier.editsOnTap(label: Int, onTap: () -> Unit): Modifier =
    heightIn(min = Sizes.touchTarget).clickable(onClickLabel = stringResource(label), onClick = onTap)

private fun LazyListScope.progressRow(detail: ItemDetail) {
    val progress = detail.progress ?: return
    item(key = "progress") {
        Row(
            Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.sm),
            verticalAlignment = Alignment.CenterVertically
        ) {
            ProgressBar(progress.done.toFloat() / progress.total, Modifier.weight(1f))
            AppText(
                stringResource(R.string.item_progress, progress.done, progress.total),
                modifier = Modifier.padding(start = Spacing.md),
                style = AppTheme.type.number
            )
        }
    }
}

@Composable
private fun Headline(detail: ItemDetail, edits: InlineEdits) {
    Row(
        Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.sm),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
        verticalAlignment = Alignment.CenterVertically
    ) {
        StatusIcon(detail.status?.toItemStatus() ?: ItemStatus.NOTE)
        val word = headlineWord(detail)
        AppText(
            word?.let { statusText(it, detail) }.orEmpty(),
            style = AppTheme.type.bodyStrong,
            modifier = Modifier.weight(1f)
        )
        if (detail.archived) {
            AppText(
                stringResource(R.string.item_archived),
                style = AppTheme.type.secondary,
                color = AppTheme.colors.ink3
            )
        }
        detail.ref?.let { ItemRef(it, Modifier.padding(end = Spacing.sm)) }
        if (showsSourceTag(LocalSourceCount.current)) SourceTag(detail.source)
    }
    if (edits.editing == EditField.TITLE) {
        TitleEditor(detail, edits)
        return
    }
    val tap = if (edits.available) {
        Modifier.editsOnTap(R.string.item_edit_title) { edits.onStart(EditField.TITLE) }
    } else {
        Modifier
    }
    AppText(
        Markdown.plainTitle(detail.title),
        modifier = tap.fillMaxWidth().padding(horizontal = Spacing.lg),
        style = titleStyle(AppTheme.type)
    )
}

/** The page title says what this is, "Task" or "Note" ("Item" only while loading); the project is a detail below. */
@Composable
private fun headerTitle(detail: ItemDetail?): String = when {
    detail == null -> stringResource(R.string.item_title)
    detail.isTask -> stringResource(R.string.item_task)
    else -> stringResource(R.string.item_note)
}

/** The word beside the status mark: how a task stands. */
internal enum class HeadlineWord { OPEN, DONE, OVERDUE, WAITING }

/** None for a note: the page title already says "Note", and the mark beside it is the web's title mark. */
internal fun headlineWord(detail: ItemDetail): HeadlineWord? = when {
    !detail.isTask -> null
    detail.done -> HeadlineWord.DONE
    detail.status == TaskStatus.OVERDUE -> HeadlineWord.OVERDUE
    detail.status == TaskStatus.WAITING -> HeadlineWord.WAITING
    else -> HeadlineWord.OPEN
}

@Composable
private fun statusText(word: HeadlineWord, detail: ItemDetail): String = when (word) {
    HeadlineWord.DONE -> stringResource(R.string.status_done)
    HeadlineWord.OVERDUE -> pluralStringResource(R.plurals.row_overdue_days, detail.daysOverdue, detail.daysOverdue)
    HeadlineWord.WAITING -> stringResource(R.string.status_waiting)
    HeadlineWord.OPEN -> stringResource(R.string.status_open)
}

@Composable
private fun Details(detail: ItemDetail, onOpenProject: (String) -> Unit, projectPath: String?, extras: ItemExtras) {
    Column {
        if (detail.isTask) AssigneeRow(detail.assignee, detail.projectId, extras)
        detail.projectName?.let { name ->
            val id = detail.projectId
            if (id != null) {
                FieldRow(stringResource(R.string.item_project), projectPath ?: name)
                AppButton(stringResource(R.string.item_open_project), {
                    onOpenProject(id)
                }, Modifier.padding(horizontal = Spacing.sm), style = ButtonStyle.LINK)
            } else {
                FieldRow(stringResource(R.string.item_project), name)
            }
        }
        detail.dueAt?.let { FieldRow(stringResource(R.string.item_due), dueDetail(it)) }
        detail.snoozedUntil?.let { FieldRow(stringResource(R.string.item_snoozed_until), dateTime(it)) }
        detail.priority?.let { FieldRow(stringResource(R.string.item_priority), stringResource(it.labelRes())) }
        detail.repeatLabel?.let { FieldRow(stringResource(R.string.repeat_title), it) }
        FieldRow(stringResource(R.string.item_created), dateTime(detail.createdAt))
        // An item never changed would say the same time twice.
        if (detail.updatedAt !=
            detail.createdAt
        ) {
            FieldRow(stringResource(R.string.item_updated), dateTime(detail.updatedAt))
        }
        SourceLink(detail)
    }
}

/** "Open in GitHub", as on the web: a synced item is changed in its source, so the page links there. */
@Composable
private fun SourceLink(detail: ItemDetail) {
    val url = detail.externalUrl
    if (isWebLink(url)) {
        val browser = LocalUriHandler.current
        AppButton(
            stringResource(R.string.item_open_in_source, sourceName(detail.source, LocalSources.current)),
            { browser.openUri(url) },
            Modifier.padding(horizontal = Spacing.sm),
            style = ButtonStyle.LINK,
            iconRes = R.drawable.ic_open_with
        )
    } else if (url.isNotBlank()) {
        FieldRow(stringResource(R.string.item_external), url)
    }
}

/** Who the task is assigned to; "Change" opens the picker of the project's people. */
@Composable
private fun AssigneeRow(assignee: String?, projectId: String?, extras: ItemExtras) {
    var editing by rememberSaveable { mutableStateOf(false) }
    val label = stringResource(R.string.item_assignee)
    val value = assignee ?: stringResource(R.string.item_assignee_nobody)
    val assign = extras.onAssign
    if (assign == null) {
        FieldRow(label, value)
        return
    }
    // The row itself changes the assignee, so the details keep their two columns.
    Guarded(extras.canEdit, extras.checklist.onExplain) { FieldRow(label, value, onClick = { editing = true }) }
    if (editing) {
        AssigneeDialog(stringResource(R.string.item_assignee_title), assignee, projectId, { name ->
            editing = false
            assign(name)
        }, { editing = false })
    }
}

private fun LazyListScope.related(
    key: String,
    title: Int,
    items: List<RelatedItem>,
    onOpen: (String) -> Unit,
    extras: ItemExtras? = null,
    onRemove: ((String) -> Unit)? = null
) {
    if (items.isEmpty()) return
    item(key = "$key-title") { SectionHeader(stringResource(title), count = items.size.toString()) }
    items(items.size, key = { "$key:${items[it].id}" }, contentType = { "related" }) { index ->
        val related = items[index]
        val content = RowContent(
            title = related.title,
            status = when {
                related.done -> ItemStatus.DONE
                related.status == TaskStatus.WAITING -> ItemStatus.WAITING
                related.status == TaskStatus.OVERDUE -> ItemStatus.OVERDUE
                else -> ItemStatus.OPEN
            },
            source = related.source,
            done = related.done
        )
        if (extras != null && onRemove != null) {
            RemovableRow(content, { onOpen(related.id) }, extras) { onRemove(related.id) }
        } else {
            ListRow(content, { onOpen(related.id) }, Modifier.padding(horizontal = Spacing.md))
        }
    }
}

private fun LazyListScope.links(
    key: String,
    title: Int,
    items: List<LinkInfo>,
    onOpen: (String) -> Unit,
    extras: ItemExtras? = null,
    onRemove: ((String) -> Unit)? = null
) {
    if (items.isEmpty()) return
    item(key = "$key-title") { SectionHeader(stringResource(title), count = items.size.toString()) }
    items(items.size, key = { "$key:${items[it].type}:${items[it].id}" }, contentType = { "link" }) { index ->
        val link = items[index]
        val content = RowContent(
            link.title,
            linkStatus(link),
            source = link.source,
            kicker = link.type.takeIf { it != DEFAULT_LINK_TYPE }?.replace('_', ' ')?.ifBlank { null },
            titleLines = LINK_TITLE_LINES
        )
        if (extras != null && onRemove != null) {
            RemovableRow(content, { onOpen(link.id) }, extras) { onRemove(link.id) }
        } else {
            ListRow(content, { onOpen(link.id) }, Modifier.padding(horizontal = Spacing.md))
        }
    }
}

/** The linked item's kind, as the web draws it; a link to an item that is gone shows it cannot be seen. */
internal fun linkStatus(link: LinkInfo): ItemStatus = when (link.isTask) {
    null -> ItemStatus.PLACEHOLDER
    false -> ItemStatus.NOTE
    true -> if (link.done == true) ItemStatus.DONE else ItemStatus.OPEN
}

private const val LINK_TITLE_LINES = 2

/** Edits a comment the server keeps; Undo in the toast puts its old text back. */
@Composable
private fun EditCommentDialog(
    projectId: String?,
    comment: ItemComment,
    close: () -> Unit,
    onEvent: (ItemActionsEvent) -> Unit
) {
    val id = comment.id ?: return
    CommentDialog(
        projectId,
        onSave = { text ->
            close()
            onEvent(ItemActionsEvent.Run(ItemAction.EditComment(id, text, comment.body)))
        },
        onDismiss = close,
        initial = comment.body,
        title = stringResource(R.string.item_edit_comment)
    )
}

/** The item picker and the comment box, opened from the More sheet and the Comments section. */
@Composable
private fun ItemPickers(
    detail: ItemDetail,
    sheet: ItemSheet,
    picker: SearchViewModel,
    open: (ItemSheet) -> Unit,
    onEvent: (ItemActionsEvent) -> Unit
) {
    val close = { open(ItemSheet.NONE) }
    val pick = { action: ItemAction ->
        close()
        onEvent(ItemActionsEvent.Run(action))
    }
    ItemPickerSheet(
        visible = sheet == ItemSheet.PICK_LINK,
        title = stringResource(R.string.item_add_link),
        search = picker,
        excludeId = detail.id,
        onPick = { pick(ItemAction.AddLink(it)) },
        onClose = close
    )
    ItemPickerSheet(
        visible = sheet == ItemSheet.PICK_WAITS,
        title = stringResource(R.string.item_add_dependency),
        search = picker,
        excludeId = detail.id,
        onPick = { pick(ItemAction.AddWaitsOn(it)) },
        onClose = close
    )
    if (sheet == ItemSheet.COMMENT) {
        CommentDialog(detail.projectId, onSave = { pick(ItemAction.Comment(it)) }, onDismiss = close)
    }
}

/**
 * Tags as chips that wrap. A tap opens the tasks with that tag; with a write key each chip also has an x, its own
 * button, that removes the tag (the toast offers Undo). Before, a tap anywhere on the chip removed it.
 */
@OptIn(ExperimentalLayoutApi::class)
private fun LazyListScope.tagChips(detail: ItemDetail, extras: ItemExtras) {
    if (detail.tags.isEmpty()) return
    item(key = "tags", contentType = "tags") {
        FlowRow(
            Modifier.fillMaxWidth().padding(horizontal = Spacing.lg),
            horizontalArrangement = Arrangement.spacedBy(Spacing.sm)
        ) {
            // As tall as a chip's 48 dp target, so the word sits level with the pills.
            Box(Modifier.heightIn(min = Sizes.touchTarget), contentAlignment = Alignment.CenterStart) {
                AppText(
                    stringResource(R.string.item_tags),
                    style = AppTheme.type.secondary,
                    color = AppTheme.colors.ink3
                )
            }
            detail.tags.forEach { tag ->
                Chip(
                    "#$tag",
                    onClick = { extras.onOpenTag(tag) },
                    description = stringResource(R.string.item_open_tag, tag),
                    onRemove = { extras.onRemoveTag(tag) }.takeIf { extras.canEdit },
                    removeDescription = stringResource(R.string.item_remove_tag, tag)
                )
            }
        }
    }
}

/** Move to a project (or out of any) and add a tag: the two edits that need a choice or a word. */
@Composable
private fun ProjectAndTagSheets(
    detail: ItemDetail,
    projects: List<ProjectSummary>,
    sheet: ItemSheet,
    open: (ItemSheet) -> Unit,
    onEvent: (ItemActionsEvent) -> Unit
) {
    val close = { open(ItemSheet.NONE) }
    val run = { action: ItemAction ->
        close()
        onEvent(ItemActionsEvent.Run(action))
    }
    val recent = LocalRecentProjects.current
    // Full paths, search and recent first, as in every project picker.
    ProjectPicker(
        visible = sheet == ItemSheet.MOVE,
        title = stringResource(R.string.item_move),
        nodes = ProjectTree.ordered(projects).filter { it.project.id != detail.projectId },
        recentIds = recent.ids,
        onPick = { id ->
            id?.let(recent.picked)
            run(ItemAction.MoveToProject(id))
        },
        onDismiss = close,
        noneLabel = if (detail.projectId != null) stringResource(R.string.item_no_project) else null
    )
    if (sheet == ItemSheet.TAG) {
        NameDialog(
            title = stringResource(R.string.item_add_tag),
            label = stringResource(R.string.item_tag_label),
            initial = "",
            onSave = { run(ItemAction.AddTag(it)) },
            onDismiss = close
        )
    }
}
