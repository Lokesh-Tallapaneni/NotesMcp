package app.notesmcp.android.ui.feature.today

import androidx.compose.foundation.layout.Arrangement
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
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.res.stringResource
import androidx.core.os.ConfigurationCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.data.outbox.isLocalRef
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.model.TodayExtras
import app.notesmcp.android.ui.common.ErrorState
import app.notesmcp.android.ui.common.FreshnessFooter
import app.notesmcp.android.ui.common.LoadingRows
import app.notesmcp.android.ui.common.LocalQuickAdd
import app.notesmcp.android.ui.common.SwipeableTaskRow
import app.notesmcp.android.ui.common.WhileVisible
import app.notesmcp.android.ui.common.itemCountText
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.common.toRowContent
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.Banner
import app.notesmcp.android.ui.designsystem.components.BannerTone
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.PullToRefreshBox
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.designsystem.tokens.rowMotion
import app.notesmcp.android.ui.feature.item.ClockContext
import app.notesmcp.android.ui.feature.tasks.BatchActionsViewModel
import app.notesmcp.android.ui.feature.tasks.BatchBar
import app.notesmcp.android.ui.feature.tasks.BatchEvent
import app.notesmcp.android.ui.feature.tasks.BatchSheet
import app.notesmcp.android.ui.feature.tasks.BatchSheets
import app.notesmcp.android.ui.feature.tasks.BatchToast
import app.notesmcp.android.ui.feature.tasks.BatchUiState
import app.notesmcp.android.ui.feature.tasks.ClearSelectionWhenRowsChange
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.util.Locale

/** Stateful wrapper: collects the view model and keeps the data fresh while the screen is visible. */
@Composable
fun TodayRoute(
    viewModel: TodayViewModel,
    batch: BatchActionsViewModel,
    clock: () -> ClockContext,
    onOpenItem: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val batchState by batch.state.collectAsStateWithLifecycle()
    ClearSelectionWhenRowsChange(Unit, batch::onEvent)
    WhileVisible(viewModel) { viewModel.keepFresh() }
    TodayScreen(state, viewModel::onEvent, modifier, onOpenItem, batchState, batch::onEvent, clock)
}

@Composable
fun TodayScreen(
    state: TodayUiState,
    onEvent: (TodayUiEvent) -> Unit,
    modifier: Modifier = Modifier,
    onOpenItem: (String) -> Unit = {},
    batch: BatchUiState = BatchUiState(),
    onBatch: (BatchEvent) -> Unit = {},
    clock: () -> ClockContext = { ClockContext(Instant.now(), ZoneOffset.UTC) }
) {
    var sheet by rememberSaveable { mutableStateOf(BatchSheet.NONE) }
    Box(modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        Box(Modifier.widthIn(max = Sizes.contentMaxWidth).fillMaxSize()) {
            when (state) {
                TodayUiState.Loading -> Column(Modifier.fillMaxSize()) {
                    Header(null)
                    LoadingRows()
                }
                is TodayUiState.Error -> Column(Modifier.fillMaxSize()) {
                    Header(null)
                    ErrorState(state.error, { onEvent(TodayUiEvent.Refresh) })
                }
                is TodayUiState.Empty -> Refreshable(state.refreshing, onEvent) {
                    item { Header(state.date) }
                    if (state.fromEarlierDay) item { EarlierDayNotice() }
                    item {
                        EmptyState(
                            title = stringResource(R.string.today_empty_all_title),
                            body = stringResource(R.string.today_empty_all_body),
                            actionLabel = stringResource(R.string.empty_add_task),
                            onAction = LocalQuickAdd.current
                        )
                    }
                    item { FreshnessFooter(state.freshness) }
                }
                is TodayUiState.Content -> Refreshable(state.refreshing, onEvent) {
                    contentItems(state, onEvent, onOpenItem, RowSelection(batch, onBatch) { sheet = it }, state.extras)
                }
            }
            BatchToast(batch.notice, onBatch, Modifier.align(Alignment.BottomCenter))
        }
        BatchSheets(sheet, clock(), { sheet = BatchSheet.NONE }, onBatch)
    }
}

/** Shown while the saved lists are an earlier day's: they are not today's until a refresh succeeds. */
@Composable
private fun EarlierDayNotice() {
    Banner(
        message = stringResource(R.string.today_earlier_day),
        tone = BannerTone.WARNING,
        modifier = Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm)
    )
}

@Composable
private fun Refreshable(
    refreshing: Boolean,
    onEvent: (TodayUiEvent) -> Unit,
    content: LazyListScope.() -> Unit
) {
    PullToRefreshBox(refreshing = refreshing, onRefresh = { onEvent(TodayUiEvent.Refresh) }) {
        LazyColumn(
            Modifier.fillMaxSize(),
            contentPadding = PaddingValues(bottom = Sizes.fabClearance),
            content = content
        )
    }
}

internal fun LazyListScope.contentItems(
    state: TodayUiState.Content,
    onEvent: (TodayUiEvent) -> Unit,
    onOpenItem: (String) -> Unit,
    selection: RowSelection,
    extras: TodayExtras?
) {
    item(key = "header", contentType = "header") {
        if (selection.state.selecting) {
            BatchBar(
                selection.state,
                selection.onEvent,
                selection.openSheet
            )
        } else {
            Header(state.date)
        }
    }
    state.refreshError?.let { error ->
        item(key = "refresh-error", contentType = "banner") {
            Banner(
                message = error.message(),
                tone = BannerTone.ERROR,
                modifier = Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
                actionLabel = stringResource(R.string.banner_action_retry),
                onAction = { onEvent(TodayUiEvent.Refresh) }
            )
        }
    }
    if (state.fromEarlierDay) item(key = "earlier-day", contentType = "banner") { EarlierDayNotice() }
    sections(state, onOpenItem, selection)
    extras?.let { todayExtraSections(it, onOpenItem) }
    item(key = "footer", contentType = "footer") { FreshnessFooter(state.freshness) }
}

private fun LazyListScope.sections(
    state: TodayUiState.Content,
    onOpenItem: (String) -> Unit,
    selection: RowSelection
) {
    section("act", R.string.today_act_now, state.actNow, R.string.today_empty_act, onOpenItem, true, selection)
    section(
        "hold",
        R.string.today_holding,
        state.holdingUp,
        R.string.today_empty_hold,
        onOpenItem,
        selection = selection
    )
    section(
        "week",
        R.string.today_rest_of_week,
        state.restOfWeek,
        R.string.today_empty_week,
        onOpenItem,
        selection = selection
    )
    if (state.backFromSnooze.isNotEmpty()) {
        section(
            "snooze",
            R.string.today_back_from_snooze,
            state.backFromSnooze,
            null,
            onOpenItem
        )
    }
}

private fun LazyListScope.section(
    key: String,
    title: Int,
    tasks: List<TaskSummary>,
    emptyText: Int?,
    onOpenItem: (String) -> Unit,
    showCount: Boolean = false,
    selection: RowSelection? = null
) {
    item(key = "$key-title", contentType = "section") { SectionTitle(title, if (showCount) tasks.size else null) }
    if (tasks.isEmpty() && emptyText != null) {
        item(key = "$key-empty", contentType = "empty") {
            AppText(
                stringResource(emptyText),
                modifier = Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
                style = AppTheme.type.secondary,
                color = AppTheme.colors.ink3
            )
        }
    }
    items(tasks.size, key = { "$key:${tasks[it].id}" }, contentType = { "task" }) { index ->
        TodayTaskRow(tasks[index], selection, onOpenItem, rowMotion())
    }
}

@Composable
private fun SectionTitle(title: Int, count: Int?) {
    Row(
        Modifier.fillMaxWidth().padding(start = Spacing.lg, end = Spacing.lg, top = Spacing.xl, bottom = Spacing.xs),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
        verticalAlignment = Alignment.CenterVertically
    ) {
        AppText(stringResource(title), style = AppTheme.type.bodyStrong)
        if (count != null) AppText(itemCountText(count), style = AppTheme.type.secondary, color = AppTheme.colors.ink3)
    }
}

@Composable
private fun Header(date: LocalDate?) {
    val locale = ConfigurationCompat.getLocales(LocalConfiguration.current)[0] ?: Locale.getDefault()
    Column(Modifier.fillMaxWidth().padding(start = Spacing.lg, end = Spacing.lg, top = Spacing.lg)) {
        if (date != null) {
            AppText(
                DateTimeFormatter.ofPattern("EEEE, d MMMM", locale).format(date),
                style = AppTheme.type.secondary,
                color = AppTheme.colors.ink3
            )
        }
        AppText(stringResource(R.string.today_title), style = AppTheme.type.pageTitleCompact)
    }
}

/** Row selection on Today: the batch state, what to do with it, and how to open its sheets. */
class RowSelection(val state: BatchUiState, val onEvent: (BatchEvent) -> Unit, val openSheet: (BatchSheet) -> Unit)

@Composable
private fun TodayTaskRow(
    task: TaskSummary,
    selection: RowSelection?,
    onOpenItem: (String) -> Unit,
    motion: Modifier
) {
    val id = task.id
    val selectable = selection != null && selection.state.canWrite && !isLocalRef(id)
    SwipeableTaskRow(
        enabled = selectable && selection?.state?.selecting != true && selection?.state?.busy != true,
        run = { selection?.onEvent(BatchEvent.RunOn(id, it, task.title)) }
    ) {
        ListRow(
            task.toRowContent(showTags = false),
            onClick = {
                if (selectable &&
                    selection?.state?.selecting == true
                ) {
                    selection.onEvent(BatchEvent.Toggle(id))
                } else {
                    onOpenItem(id)
                }
            },
            modifier = motion.padding(horizontal = Spacing.md),
            onLongClick = if (selectable) {
                { selection?.onEvent(BatchEvent.Toggle(id)) }
            } else {
                null
            },
            selected = selection != null && id in selection.state.selected
        )
    }
}
