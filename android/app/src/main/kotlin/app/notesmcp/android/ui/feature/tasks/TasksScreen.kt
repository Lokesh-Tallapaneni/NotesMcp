package app.notesmcp.android.ui.feature.tasks

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.data.outbox.isLocalRef
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.model.ProjectSummary
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.task.SavedView
import app.notesmcp.android.domain.task.SectionKey
import app.notesmcp.android.domain.task.TaskSection
import app.notesmcp.android.domain.task.TaskTab
import app.notesmcp.android.domain.task.TaskTotals
import app.notesmcp.android.ui.common.BoardMoveSheet
import app.notesmcp.android.ui.common.BoardMoves
import app.notesmcp.android.ui.common.ErrorState
import app.notesmcp.android.ui.common.FreshnessFooter
import app.notesmcp.android.ui.common.HeaderIconButton
import app.notesmcp.android.ui.common.LoadMoreRow
import app.notesmcp.android.ui.common.LoadingRows
import app.notesmcp.android.ui.common.LocalOpenItem
import app.notesmcp.android.ui.common.LocalQuickAdd
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SearchIcon
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.SwipeableTaskRow
import app.notesmcp.android.ui.common.WhileVisible
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.common.openingFrom
import app.notesmcp.android.ui.common.progressiveRowLimit
import app.notesmcp.android.ui.common.rememberBoardMoves
import app.notesmcp.android.ui.common.toRowContent
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.Banner
import app.notesmcp.android.ui.designsystem.components.BannerTone
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.components.FlatListRow
import app.notesmcp.android.ui.designsystem.components.LocalRowTextCache
import app.notesmcp.android.ui.designsystem.components.PullToRefreshBox
import app.notesmcp.android.ui.designsystem.components.TabItem
import app.notesmcp.android.ui.designsystem.components.TabStrip
import app.notesmcp.android.ui.designsystem.components.asHeading
import app.notesmcp.android.ui.designsystem.components.listBottomPadding
import app.notesmcp.android.ui.designsystem.components.rememberRowTextCache
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.LocalTabSlide
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.designsystem.tokens.rememberTabSlide
import app.notesmcp.android.ui.designsystem.tokens.rowMotion
import app.notesmcp.android.ui.feature.item.ClockContext
import app.notesmcp.android.ui.feature.projects.CatalogActionsViewModel
import app.notesmcp.android.ui.feature.projects.CatalogEvent
import app.notesmcp.android.ui.feature.projects.CatalogToast
import app.notesmcp.android.ui.feature.projects.NameDialog
import java.time.Instant
import java.time.ZoneOffset
import kotlinx.coroutines.CoroutineDispatcher

@Composable
fun TasksRoute(
    viewModel: TasksViewModel,
    views: ResourceViewModel<List<SavedView>>,
    catalog: CatalogActionsViewModel,
    batch: BatchActionsViewModel,
    clock: () -> ClockContext,
    onOpenItem: (String) -> Unit,
    initialFilter: String?,
    onFilterApplied: () -> Unit,
    modifier: Modifier = Modifier,
    work: CoroutineDispatcher? = null,
    projects: List<ProjectSummary> = emptyList()
) {
    val latest by viewModel.state.collectAsStateWithLifecycle()
    // One cache of row text for the list; a new result is measured into it off the main thread before it shows.
    val rowCache = rememberRowTextCache()
    val state = warmedState(latest, rowCache, work) { batch.state.value.canWrite }
    // Kept as a State and read only inside the filter box, so a keystroke recomposes the box, not the list.
    val typed = viewModel.filterText.collectAsStateWithLifecycle()
    val searching = viewModel.searchingAll.collectAsStateWithLifecycle()
    WhileVisible(viewModel) { viewModel.keepFresh() }
    LaunchedEffect(initialFilter) {
        if (initialFilter != null) {
            viewModel.onEvent(TasksUiEvent.FilterChanged(initialFilter))
            onFilterApplied()
        }
    }
    val batchState by batch.state.collectAsStateWithLifecycle()
    LaunchedEffect(batchState.notice?.id) {
        if (batchState.notice?.changedTheList() == true) viewModel.onEvent(TasksUiEvent.TasksChanged)
    }
    ClearSelectionWhenRowsChange((state as? TasksUiState.Content)?.query, batch::onEvent)
    val viewsState by views.state.collectAsStateWithLifecycle()
    val catalogState by catalog.state.collectAsStateWithLifecycle()
    WhileVisible(views) { views.keepFresh() }
    val saved = (viewsState as? ResourceState.Content)?.value.orEmpty()
    val sheet = (state as? TasksUiState.Content)?.let {
        TaskViewSheetState(it.query, saved, catalogState, it.mineAvailable)
    }
    CompositionLocalProvider(LocalRowTextCache provides rowCache) {
        TasksScreen(
            state,
            viewModel::onEvent,
            modifier,
            onOpenItem,
            batchState,
            batch::onEvent,
            clock,
            sheet,
            catalog::onEvent,
            { typed.value },
            { searching.value },
            projects = projects
        )
    }
}

@Composable
fun TasksScreen(
    state: TasksUiState,
    onEvent: (TasksUiEvent) -> Unit,
    modifier: Modifier = Modifier,
    onOpenItem: (String) -> Unit = {},
    batch: BatchUiState = BatchUiState(),
    onBatch: (BatchEvent) -> Unit = {},
    clock: () -> ClockContext = { ClockContext(Instant.now(), ZoneOffset.UTC) },
    viewSheet: TaskViewSheetState? = null,
    onCatalog: (CatalogEvent) -> Unit = {},
    filterText: (() -> String)? = null,
    searchingAll: () -> Boolean = { false },
    projects: List<ProjectSummary> = emptyList()
) {
    var sheet by rememberSaveable { mutableStateOf(BatchSheet.NONE) }
    var viewOpen by rememberSaveable { mutableStateOf(false) }
    var naming by rememberSaveable { mutableStateOf(false) }
    var renaming by remember { mutableStateOf<SavedView?>(null) }
    val moves = rememberBoardMoves()
    Box(modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        Column(Modifier.widthIn(max = Sizes.contentMaxWidth).fillMaxSize()) {
            when (state) {
                TasksUiState.Loading -> {
                    Title(null)
                    LoadingRows()
                }
                is TasksUiState.Error -> {
                    Title(null)
                    ErrorState(state.error, { onEvent(TasksUiEvent.Refresh) })
                }
                is TasksUiState.Content -> ContentBody(
                    state,
                    onEvent,
                    onOpenItem,
                    batch,
                    onBatch,
                    { sheet = it },
                    moves,
                    viewSheet?.views.orEmpty(),
                    filterText,
                    searchingAll
                ) { viewOpen = true }
            }
        }
        val shown = (state as? TasksUiState.Content)?.rows.orEmpty()
        BatchSheets(sheet, clock(), { sheet = it }, onBatch, batch, projects, selectableIds(shown))
        BoardMoveSheet(moves)
        if (viewSheet != null) {
            TaskViewSheet(viewOpen, viewSheet, onEvent, onCatalog, { naming = true }, { renaming = it }) {
                viewOpen = false
            }
            renaming?.let { view ->
                NameDialog(
                    title = stringResource(R.string.tasks_rename_view),
                    label = stringResource(R.string.tasks_view_name),
                    initial = view.name,
                    onSave = { name ->
                        renaming = null
                        onCatalog(CatalogEvent.Run(CatalogAction.RenameView(view.id, name)))
                    },
                    onDismiss = { renaming = null }
                )
            }
            if (naming) {
                NameDialog(
                    title = stringResource(R.string.tasks_save_view),
                    label = stringResource(R.string.tasks_view_name),
                    initial = "",
                    onSave = { name ->
                        naming = false
                        onCatalog(CatalogEvent.Run(CatalogAction.SaveView(name, viewSheet.query)))
                    },
                    onDismiss = { naming = false }
                )
            }
        }
        BatchToast(batch.notice, onBatch, Modifier.align(Alignment.BottomCenter))
        CatalogToast(viewSheet?.catalog?.notice, onCatalog, Modifier.align(Alignment.BottomCenter))
    }
}

@Composable
private fun ContentBody(
    state: TasksUiState.Content,
    onEvent: (TasksUiEvent) -> Unit,
    onOpenItem: (String) -> Unit,
    batch: BatchUiState,
    onBatch: (BatchEvent) -> Unit,
    onOpenSheet: (BatchSheet) -> Unit,
    moves: BoardMoves,
    views: List<SavedView>,
    filterText: (() -> String)?,
    searchingAll: () -> Boolean,
    onOpenView: () -> Unit
) {
    var filtering by rememberSaveable { mutableStateOf(false) }
    // A new filter result is revealed a few rows per frame, so the frame that applies it stays short.
    val rowLimit = progressiveRowLimit(state.query)
    // Rows enter from the side of the tab just chosen; a reload or a filter never starts it.
    val slide = rememberTabSlide(state.tabs.indexOfFirst { it.tab == state.query.tab })
    // A filter that arrives with text (a tag tapped elsewhere) keeps its field open while it is edited.
    LaunchedEffect(state.query.text.isNotEmpty()) { if (state.query.text.isNotEmpty()) filtering = true }
    // Back closes an open filter and empties it, since a field holding text stays open; a selection goes first. It
    // empties it even when the query is still empty: text typed in the last 200 ms has not reached the query yet.
    // Focus goes first, so the keyboard hands over what it was composing now, not after the text is emptied, which
    // would put the text back and open the filter again.
    val focusManager = LocalFocusManager.current
    BackHandler(enabled = filtering || state.query.text.isNotEmpty()) {
        focusManager.clearFocus(force = true)
        filtering = false
        onEvent(TasksUiEvent.FilterChanged(""))
    }
    ClearSelectionOnBack(batch, onBatch)
    // A board with only hidden done tasks still shows, so its Done column can offer them.
    val boardHasDone = state.query.onBoard && state.totals.done > 0
    val showEmpty = state.rows.isEmpty() && !searchingAll() && !boardHasDone
    PullToRefreshBox(refreshing = state.refreshing, onRefresh = { onEvent(TasksUiEvent.Refresh) }) {
        // The route's cache when there is one (tests draw the screen alone), else one for this list.
        val rowCache = LocalRowTextCache.current ?: rememberRowTextCache()
        CompositionLocalProvider(LocalRowTextCache provides rowCache, LocalTabSlide provides slide.modifier) {
            LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = listBottomPadding())) {
                item(key = "title", contentType = "title") {
                    SelectionHeader(batch, onBatch, onOpenSheet) {
                        Title(state) {
                            HeaderActions(
                                onToggleFilter = { filtering = !filtering },
                                onOpenView = onOpenView,
                                searching = searchingAll
                            )
                        }
                    }
                }
                item(key = "controls", contentType = "controls") {
                    Controls(state, onEvent, views, filtering || state.query.text.isNotEmpty(), filterText)
                }
                state.refreshError?.let { error ->
                    item(key = "refresh-error", contentType = "banner") {
                        Banner(
                            message = error.message(),
                            tone = BannerTone.ERROR,
                            modifier = Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
                            actionLabel = stringResource(R.string.banner_action_retry),
                            onAction = { onEvent(TasksUiEvent.Refresh) }
                        )
                    }
                }
                // While the server is still answering, "No tasks here" would be a guess.
                if (showEmpty) {
                    item(key = "empty", contentType = "empty") { EmptyRows(state.hasAnyTasks) }
                } else if (state.query.onBoard) {
                    item(key = "board", contentType = "board") {
                        TaskBoardView(state, moves, onEvent, onOpenItem, onBatch)
                    }
                }
                if (!state.query.onBoard) {
                    taskSections(state.sections, batch, onBatch, onOpenItem, rowLimit, partial = state.truncated)
                }
                if (state.moreLeft > 0 && rowLimit == Int.MAX_VALUE) {
                    item(key = "load-more", contentType = "load-more") {
                        LoadMoreRow(state.moreLeft, state.refreshing) { onEvent(TasksUiEvent.LoadMore) }
                    }
                }
                // At the end of the list, not above it: a filter that ends the cut-off must not move the rows.
                if (state.truncated) {
                    item(key = "truncated", contentType = "banner") {
                        Banner(
                            message = truncatedText(state.totals),
                            tone = BannerTone.WARNING,
                            modifier = Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm)
                        )
                    }
                }
                item(key = "footer", contentType = "footer") { FreshnessFooter(state.freshness) }
            }
        }
    }
}

internal fun LazyListScope.taskSections(
    sections: List<TaskSection>,
    batch: BatchUiState,
    onBatch: (BatchEvent) -> Unit,
    onOpenItem: (String) -> Unit,
    limit: Int = Int.MAX_VALUE,
    // The server held back some tasks, so a header can only count the ones this phone has.
    partial: Boolean = false
) {
    var left = limit
    // Every task the list holds, in the order shown, so the page a row opens can step through them.
    val ids = sections.flatMap { section -> section.rows.map { it.id } }
    sections.forEach { section ->
        if (left <= 0) return
        val heading = section.key
        val rows = if (section.rows.size > left) section.rows.take(left) else section.rows
        left -= rows.size
        if (heading != SectionKey.Everything) {
            item(key = "section-$heading", contentType = "section") {
                val size = section.rows.size
                SectionHeader(
                    heading.title(),
                    count = if (partial) stringResource(R.string.tasks_group_loaded, size) else size.toString()
                )
            }
        }
        items(rows, key = { "$heading:${it.id}" }, contentType = { "task" }) { task ->
            TaskListRow(task, batch, onBatch, openingFrom(ids, onOpenItem), rowMotion())
        }
    }
}

/**
 * One task in the list: tap opens (or toggles while selecting), long press selects, swipe runs the set action and the
 * circle completes it. The circle works when a swipe would; while selecting it is a plain mark in the same lane.
 */
@Composable
private fun TaskListRow(
    task: TaskSummary,
    batch: BatchUiState,
    onBatch: (BatchEvent) -> Unit,
    onOpenItem: (String) -> Unit,
    motion: Modifier
) {
    val selectable = batch.canWrite && !isLocalRef(task.id)
    val actable = selectable && !batch.selecting && !batch.busy
    val run = { action: ItemAction -> onBatch(BatchEvent.RunOn(task.id, action, task.title)) }
    SwipeableTaskRow(enabled = actable, run = run, dueAt = task.dueAt) {
        FlatListRow(
            task.toRowContent(),
            onClick = {
                if (batch.selecting &&
                    selectable
                ) {
                    onBatch(BatchEvent.Toggle(task.id))
                } else {
                    onOpenItem(task.id)
                }
            },
            modifier = motion.padding(horizontal = Spacing.md),
            onLongClick = if (selectable) {
                { onBatch(BatchEvent.Toggle(task.id)) }
            } else {
                null
            },
            selected = task.id in batch.selected || task.id == LocalOpenItem.current,
            onComplete = if (actable) {
                { run(ItemAction.Complete()) }
            } else {
                null
            },
            completeLane = selectable
        )
    }
}

@Composable
private fun Title(state: TasksUiState.Content?, actions: (@Composable () -> Unit)? = null) {
    Row(
        Modifier.fillMaxWidth().padding(start = Spacing.lg, end = Spacing.sm, top = Spacing.lg),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(Modifier.weight(1f)) {
            AppText(stringResource(R.string.tasks_title), Modifier.asHeading(), style = AppTheme.type.pageTitleCompact)
            if (state != null) {
                // A cut list without the server's count only knows its own rows: the figure is a lower bound.
                val exact = !state.truncated || state.totals.open != state.totals.listed
                val totals = if (exact) R.string.tasks_totals else R.string.tasks_totals_at_least
                AppText(
                    stringResource(totals, state.totals.open, state.totals.done),
                    style = AppTheme.type.secondary,
                    color = AppTheme.colors.ink3
                )
            }
        }
        actions?.invoke()
    }
}

/**
 * The funnel opens the filter field beside the display settings (Show done, Assigned to me, grouping, views); the
 * magnifier opens Search across everything, as on every other screen, so the same icon never means a narrower search.
 */
@Composable
private fun HeaderActions(onToggleFilter: () -> Unit, onOpenView: () -> Unit, searching: () -> Boolean = { false }) {
    val busy = searching()
    // While the server is searching every task the funnel dims and says so; nothing else on screen moves.
    HeaderIconButton(
        R.drawable.ic_filter,
        stringResource(if (busy) R.string.tasks_searching_all else R.string.tasks_filter_open),
        onToggleFilter,
        Modifier.alpha(if (busy) SEARCHING_ALPHA else 1f)
    )
    HeaderIconButton(R.drawable.ic_tune, stringResource(R.string.tasks_view_title), onOpenView)
    SearchIcon()
}

private const val SEARCHING_ALPHA = 0.4f

/** Saved views sit beside the built-in tabs; their keys cannot clash with a tab's name. */
private const val VIEW_PREFIX = "view:"

/** One line of tabs, then the filter field only while it is open or holds text. */
@Composable
private fun Controls(
    state: TasksUiState.Content,
    onEvent: (TasksUiEvent) -> Unit,
    views: List<SavedView>,
    showFilter: Boolean,
    filterText: (() -> String)?
) {
    Column(Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm)) {
        val viewTabs = views.map { TabItem(VIEW_PREFIX + it.id, it.name, null) }
        val activeView = views.firstOrNull { it.query == state.query }
        TabStrip(
            tabs = state.tabs.map { TabItem(it.tab.name, stringResource(it.tab.label()), it.count) } + viewTabs,
            selectedKey = activeView?.let { VIEW_PREFIX + it.id } ?: state.query.tab.name,
            onSelect = { key ->
                val view = views.firstOrNull { VIEW_PREFIX + it.id == key }
                if (view != null) {
                    onEvent(TasksUiEvent.ViewApplied(view.query))
                } else {
                    onEvent(TasksUiEvent.SelectTab(TaskTab.valueOf(key)))
                }
            }
        )
        if (showFilter) FilterField(filterText ?: { state.query.text }, onEvent)
    }
}

@Composable
private fun FilterField(text: () -> String, onEvent: (TasksUiEvent) -> Unit) {
    val focus = remember { FocusRequester() }
    // Opened empty means the person tapped the funnel to type, so the cursor goes there.
    LaunchedEffect(Unit) { if (text().isEmpty()) focus.requestFocus() }
    AppTextField(
        value = text(),
        onValueChange = { onEvent(TasksUiEvent.FilterChanged(it)) },
        modifier = Modifier.padding(top = Spacing.md),
        placeholder = stringResource(R.string.tasks_filter_placeholder),
        focusRequester = focus
    )
}

@Composable
private fun EmptyRows(hasAnyTasks: Boolean) {
    if (hasAnyTasks) {
        EmptyState(stringResource(R.string.tasks_empty_title), body = stringResource(R.string.tasks_empty_body))
    } else {
        EmptyState(
            stringResource(R.string.tasks_empty_fresh_title),
            body = stringResource(R.string.tasks_empty_fresh_body),
            actionLabel = stringResource(R.string.empty_add_task),
            onAction = LocalQuickAdd.current?.let { add -> { add.open(asTask = true) } }
        )
    }
}

internal fun TaskTab.label(): Int = when (this) {
    TaskTab.ALL_OPEN -> R.string.tasks_tab_all_open
    TaskTab.OVERDUE -> R.string.tasks_tab_overdue
    TaskTab.DUE_TODAY -> R.string.tasks_tab_due_today
    TaskTab.WAITING -> R.string.tasks_tab_waiting
    TaskTab.NO_DUE -> R.string.tasks_tab_no_due
}

/** With the server's count the banner says exactly how much is shown ("the first 2,000 of 2,612"). */
@Composable
private fun truncatedText(totals: TaskTotals): String = if (totals.open > totals.listed) {
    stringResource(R.string.tasks_truncated_of, totals.listed, totals.open)
} else {
    stringResource(R.string.tasks_truncated)
}
