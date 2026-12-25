package app.notesmcp.android.ui.feature.records

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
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
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.format.Names
import app.notesmcp.android.domain.format.RecordBreaks
import app.notesmcp.android.domain.model.ItemComment
import app.notesmcp.android.domain.model.RecordDetail
import app.notesmcp.android.domain.model.RecordFieldKind
import app.notesmcp.android.domain.model.RecordRef
import app.notesmcp.android.domain.model.RecordRows
import app.notesmcp.android.domain.model.RecordTypeDefinition
import app.notesmcp.android.domain.model.RecordTypeSummary
import app.notesmcp.android.domain.model.RecordsOverview
import app.notesmcp.android.domain.record.RecordBoard
import app.notesmcp.android.domain.record.RecordTableQuery
import app.notesmcp.android.domain.record.RecordView
import app.notesmcp.android.ui.common.BoardMoveSheet
import app.notesmcp.android.ui.common.CommentThreadActions
import app.notesmcp.android.ui.common.FieldRow
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.LoadMoreRow
import app.notesmcp.android.ui.common.LocalOpenItem
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.ThreadProblem
import app.notesmcp.android.ui.common.WhileVisible
import app.notesmcp.android.ui.common.commentThread
import app.notesmcp.android.ui.common.openingFrom
import app.notesmcp.android.ui.common.rememberBoardMoves
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.Banner
import app.notesmcp.android.ui.designsystem.components.BannerTone
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** Values of a row's own fields shown after its title; more would wrap on a phone. */
private const val ROW_VALUES = 2

/** Every project's record types. Tapping one opens its records. */
@Composable
fun RecordsRoute(
    viewModel: ResourceViewModel<RecordsOverview>,
    onOpenType: (projectId: String, typeName: String) -> Unit,
    modifier: Modifier = Modifier
) {
    ResourceRoute(viewModel, stringResource(R.string.records_title), modifier) { overview ->
        if (overview.projects.isEmpty()) {
            item(key = "empty") {
                EmptyState(stringResource(R.string.records_empty), body = stringResource(R.string.records_empty_body))
            }
        }
        overview.projects.forEach { project ->
            item(key = "project:${project.id}") { SectionHeader(project.name) }
            items(project.types, key = { "type:${project.id}:${it.name}" }) { type ->
                ListRow(
                    recordRowContent(Names.human(type.name), typeMeta(type)),
                    { onOpenType(project.id, type.name) },
                    Modifier.padding(horizontal = Spacing.md),
                    selected = "${project.id}/${type.name}" == LocalOpenItem.current
                )
            }
        }
    }
}

@Composable
private fun typeMeta(type: RecordTypeSummary): List<String> = listOfNotNull(
    pluralStringResource(R.plurals.records_count, type.records, type.records),
    type.violations.takeIf { it > 0 }?.let { pluralStringResource(R.plurals.records_breaking, it, it) }
)

/**
 * The records of one type, as compact rows, sorted and filtered by the chips above them; [rows] gives the list for a
 * query (each query is its own saved answer) and [onLoadMore] reads one more page of it.
 */
@Composable
fun RecordTypeRoute(
    definition: ResourceViewModel<RecordTypeDefinition>,
    views: ResourceViewModel<List<RecordView>>,
    rows: @Composable (RecordTableQuery) -> ResourceViewModel<RecordRows>,
    onLoadMore: suspend (RecordTableQuery) -> AppResult<Unit>,
    title: String,
    onBack: () -> Unit,
    onOpenRecord: (String) -> Unit,
    batch: RecordBatchViewModel,
    board: RecordBoardViewModel,
    modifier: Modifier = Modifier
) {
    val picking by batch.state.collectAsStateWithLifecycle()
    val boardState by board.state.collectAsStateWithLifecycle()
    BackHandler(enabled = picking.selecting, onBack = batch::clear)
    val definitionState by definition.state.collectAsStateWithLifecycle()
    WhileVisible(definition) { definition.keepFresh() }
    val type = (definitionState as? ResourceState.Content)?.value
    val viewsState by views.state.collectAsStateWithLifecycle()
    WhileVisible(views) { views.keepFresh() }
    val savedViews = (viewsState as? ResourceState.Content)?.value.orEmpty()
    var saved by rememberSaveable { mutableStateOf("") }
    val query = RecordTableQuery.decode(saved).let { asked -> type?.let { asked.keepOffered(it) } ?: asked }
    val change = { next: RecordTableQuery -> saved = next.encode() }
    var sheet by rememberSaveable { mutableStateOf<RecordTableSheet?>(null) }
    // The layout and its field, like the web's ?layout=board&by=; a type without an enum field has only the table.
    var boardAsked by rememberSaveable { mutableStateOf(false) }
    var groupBy by rememberSaveable { mutableStateOf<String?>(null) }
    val boardType = type?.takeIf { boardAsked && RecordBoard.groupable(it).isNotEmpty() }
    val onBoard = boardType != null
    if (boardType != null) LaunchedEffect(boardType, query, groupBy) { board.show(boardType, query, groupBy) }
    val moves = rememberBoardMoves()
    Box(modifier) {
        ResourceRoute(
            rows(query),
            title,
            onBack = onBack,
            above = type?.let {
                {
                    RecordSelectionArea(picking, batch, it) {
                        RecordDisplayButton(savedViews, it, query, onBoard) { sheet = RecordTableSheet.DISPLAY }
                    }
                }
            }
        ) { page ->
            if (onBoard) {
                item(key = "board", contentType = "board") { RecordBoardView(boardState, board, moves, onOpenRecord) }
                return@ResourceRoute
            }
            if (page.rows.isEmpty()) {
                item(key = "empty") {
                    EmptyState(
                        stringResource(
                            if (query.isDefault) R.string.records_type_empty else R.string.records_filtered_empty
                        )
                    )
                }
            }
            val ids = page.rows.map { it.id }
            items(page.rows, key = { "record:${it.id}" }) { row ->
                val open = openingFrom(ids, onOpenRecord)
                ListRow(
                    recordRowContent(
                        row.title,
                        row.cells.take(ROW_VALUES).map { it.text },
                        // A row stored breaking rules says how many first, the same words as the web.
                        due = row.breaks.takeIf { it > 0 }?.let {
                            pluralStringResource(R.plurals.record_breaks_rules, it, it)
                        }
                    ),
                    { if (picking.selecting) batch.toggle(row.id, row.title) else open(row.id) },
                    Modifier.padding(horizontal = Spacing.md),
                    onLongClick = { batch.toggle(row.id, row.title) },
                    selected = row.id in picking.selected || row.id == LocalOpenItem.current
                )
            }
            if (page.hasMore) {
                item(key = "load-more", contentType = "load-more") {
                    LoadMoreRow(page.total - page.rows.size) { onLoadMore(query) }
                }
            }
        }
        type?.let {
            val close = { sheet = null }
            val layout = RecordLayout(onBoard, boardState.field, { on -> boardAsked = on }) { field -> groupBy = field }
            RecordDisplaySheet(sheet == RecordTableSheet.DISPLAY, savedViews, it, query, change, layout, { open ->
                sheet = open
            }, close)
            RecordSortSheet(sheet == RecordTableSheet.SORT, it, query, change, close)
            RecordFilterSheet(sheet == RecordTableSheet.FILTER, it, query, change, close)
            RecordSetFieldSheet(picking, it, batch)
        }
        BoardMoveSheet(moves)
        RecordDeleteConfirm(picking, batch)
        RecordBatchToast(picking, batch, Modifier.align(Alignment.BottomCenter))
        RecordBoardToast(boardState.notice, board, Modifier.align(Alignment.BottomCenter))
    }
}

/** One record: its values, what it points at, what points at it, linked items and any rule it breaks. */
@Composable
fun RecordRoute(
    viewModel: ResourceViewModel<RecordDetail>,
    comments: RecordCommentsViewModel,
    onBack: () -> Unit,
    onOpenRecord: (String) -> Unit,
    onOpenItem: (String) -> Unit,
    onEdit: (RecordDetail) -> Unit,
    modifier: Modifier = Modifier,
    headerEnd: (@Composable () -> Unit)? = null
) {
    val thread by comments.state.collectAsStateWithLifecycle()
    val resource by viewModel.state.collectAsStateWithLifecycle()
    val shown = (resource as? ResourceState.Content)?.value
    var writing by remember { mutableStateOf(false) }
    var editing by remember { mutableStateOf<ItemComment?>(null) }
    val actions = recordCommentActions(thread, comments) {
        editing = it
        writing = true
    }
    Box(modifier) {
        RecordPage(
            viewModel,
            RecordPageActions(actions, thread.canWrite, onBack, onOpenRecord, onOpenItem, onEdit),
            thread.comments,
            thread.error?.let { ThreadProblem(it, comments::reload) },
            comments::reload,
            shown?.title,
            headerEnd
        )
        if (shown != null && writing) {
            RecordCommentBox(shown.projectId, editing, comments) {
                writing = false
                editing = null
            }
        }
        RecordCommentToast(thread.notice, shown?.title.orEmpty(), comments, Modifier.align(Alignment.BottomCenter))
    }
}

/** What a record's page does; [canEdit] is false offline or with a read-only key, like the comment buttons. */
private class RecordPageActions(
    val comments: CommentThreadActions,
    val canEdit: Boolean,
    val onBack: () -> Unit,
    val onOpenRecord: (String) -> Unit,
    val onOpenItem: (String) -> Unit,
    val onEdit: (RecordDetail) -> Unit
)

@Composable
private fun RecordPage(
    viewModel: ResourceViewModel<RecordDetail>,
    actions: RecordPageActions,
    comments: List<ItemComment>,
    commentsProblem: ThreadProblem?,
    reloadComments: () -> Unit,
    title: String?,
    headerEnd: (@Composable () -> Unit)?
) {
    // The record's own title heads the page; its type and project are the line under it.
    ResourceRoute(
        viewModel,
        title ?: stringResource(R.string.record_title),
        Modifier,
        actions.onBack,
        subtitle = { "${Names.human(it.typeName)} · ${it.projectName}" },
        headerEnd = headerEnd,
        alsoRefresh = reloadComments
    ) { detail ->
        item(key = "edit") {
            Guarded(actions.canEdit, actions.comments.onExplain) {
                AppButton(
                    stringResource(R.string.action_edit),
                    { actions.onEdit(detail) },
                    Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
                    enabled = actions.canEdit
                )
            }
        }
        recordFields(detail)
        recordLinks(detail, actions.onOpenRecord, actions.onOpenItem)
        commentThread("record-comments", comments, actions.comments, commentsProblem)
    }
}

private fun LazyListScope.recordLinks(
    detail: RecordDetail,
    onOpenRecord: (String) -> Unit,
    onOpenItem: (String) -> Unit
) {
    if (detail.references.isNotEmpty()) {
        item(key = "refs") { SectionHeader(stringResource(R.string.record_points_to)) }
        items(detail.references, key = { "ref:${it.field}:${it.id}" }) {
            val archived = if (it.archived) listOf(stringResource(R.string.item_archived)) else emptyList()
            val meta = listOf(fieldLabel(it.field), Names.human(it.typeName)) + archived
            linkRow(recordRowContent(it.title, meta)) { onOpenRecord(it.id) }
        }
    }
    detail.referencedBy.forEach { group ->
        item(key = "by:${group.typeName}:${group.field}") {
            SectionHeader(
                stringResource(R.string.record_pointed_at_by, Names.human(group.typeName), fieldLabel(group.field)),
                count = group.count.toString()
            )
        }
        items(group.items, key = { "by:${group.typeName}:${group.field}:${it.id}" }) { ref: RecordRef ->
            linkRow(recordRowContent(ref.title, emptyList())) { onOpenRecord(ref.id) }
        }
    }
    if (detail.links.isNotEmpty()) {
        item(key = "items") { SectionHeader(stringResource(R.string.record_linked_items)) }
        items(detail.links, key = { "link:${it.itemId}" }) {
            val meta = listOf(it.linkType).filter(String::isNotBlank)
            linkRow(RowContent(it.title, ItemStatus.NOTE, meta, statusSaid = false)) { onOpenItem(it.itemId) }
        }
    }
}

/**
 * The record's values in its type's order. A record stored breaking rules (report mode) says so once at the top, and
 * each break sits under its field, which shows even when it is empty, as on the web.
 */
private fun LazyListScope.recordFields(detail: RecordDetail) {
    val valued = detail.definition.fields.filter { it.kind != RecordFieldKind.REFERENCE }.map { it.name }
    val breaks = RecordBreaks.split(detail.violations, valued.toSet())
    val cells = detail.fields.associateBy { it.name }
    if (detail.violations.isNotEmpty()) {
        item(key = "breaks") {
            val count = detail.violations.size
            val said = pluralStringResource(R.plurals.record_breaks_summary, count, count)
            Banner(
                listOfNotNull(said, breaks.loose).joinToString(" "),
                Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
                tone = BannerTone.ERROR
            )
        }
    }
    val shown = valued.filter { it in cells || it in breaks.byField }
    items(shown, key = { "field:$it" }) { name ->
        FieldRow(fieldLabel(name), cells[name]?.text.orEmpty(), problem = breaks.byField[name])
    }
}

@Composable
private fun linkRow(content: RowContent, onClick: () -> Unit) {
    ListRow(content, onClick, Modifier.padding(horizontal = Spacing.md))
}

/** A record or record type as a row: the records icon, so it never reads as a note. */
internal fun recordRowContent(title: String, meta: List<String>, due: String? = null): RowContent =
    RowContent(title, ItemStatus.NOTE, meta, due = due, iconRes = R.drawable.ic_records, statusSaid = false)
