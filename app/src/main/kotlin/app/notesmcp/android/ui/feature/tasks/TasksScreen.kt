package app.notesmcp.android.ui.feature.tasks

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.data.outbox.isLocalRef
import app.notesmcp.android.domain.task.TaskTab
import app.notesmcp.android.ui.common.ErrorState
import app.notesmcp.android.ui.common.FreshnessFooter
import app.notesmcp.android.ui.common.LoadingRows
import app.notesmcp.android.ui.common.WhileVisible
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.common.toRowContent
import app.notesmcp.android.ui.designsystem.components.AppSwitch
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.Banner
import app.notesmcp.android.ui.designsystem.components.BannerTone
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.PullToRefreshBox
import app.notesmcp.android.ui.designsystem.components.TabItem
import app.notesmcp.android.ui.designsystem.components.TabStrip
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.feature.item.ClockContext
import java.time.Instant
import java.time.ZoneOffset

@Composable
fun TasksRoute(
    viewModel: TasksViewModel,
    batch: BatchActionsViewModel,
    clock: () -> ClockContext,
    onOpenItem: (String) -> Unit,
    initialFilter: String?,
    onFilterApplied: () -> Unit,
    modifier: Modifier = Modifier
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    WhileVisible(viewModel) { viewModel.keepFresh() }
    LaunchedEffect(initialFilter) {
        if (initialFilter != null) {
            viewModel.onEvent(TasksUiEvent.FilterChanged(initialFilter))
            onFilterApplied()
        }
    }
    val batchState by batch.state.collectAsStateWithLifecycle()
    TasksScreen(state, viewModel::onEvent, modifier, onOpenItem, batchState, batch::onEvent, clock)
}

@Composable
fun TasksScreen(
    state: TasksUiState,
    onEvent: (TasksUiEvent) -> Unit,
    modifier: Modifier = Modifier,
    onOpenItem: (String) -> Unit = {},
    batch: BatchUiState = BatchUiState(),
    onBatch: (BatchEvent) -> Unit = {},
    clock: () -> ClockContext = { ClockContext(Instant.now(), ZoneOffset.UTC) }
) {
    var sheet by rememberSaveable { mutableStateOf(BatchSheet.NONE) }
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
                is TasksUiState.Content -> ContentBody(state, onEvent, onOpenItem, batch, onBatch) { sheet = it }
            }
        }
        BatchSheets(sheet, clock(), { sheet = BatchSheet.NONE }, onBatch)
        BatchToast(batch.notice, onBatch, Modifier.align(Alignment.BottomCenter))
    }
}

@Composable
private fun ContentBody(
    state: TasksUiState.Content,
    onEvent: (TasksUiEvent) -> Unit,
    onOpenItem: (String) -> Unit,
    batch: BatchUiState,
    onBatch: (BatchEvent) -> Unit,
    onOpenSheet: (BatchSheet) -> Unit
) {
    PullToRefreshBox(refreshing = state.refreshing, onRefresh = { onEvent(TasksUiEvent.Refresh) }) {
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = Spacing.xxl)) {
            item(key = "title", contentType = "title") {
                if (batch.selecting) BatchBar(batch, onBatch, onOpenSheet) else Title(state)
            }
            item(key = "controls", contentType = "controls") { Controls(state, onEvent) }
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
            if (state.rows.isEmpty()) {
                item(key = "empty", contentType = "empty") { EmptyRows(state.hasAnyTasks) }
            }
            items(state.rows, key = { it.id }, contentType = { "task" }) { task ->
                val selectable = batch.canWrite && !isLocalRef(task.id)
                ListRow(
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
                    modifier = Modifier.padding(horizontal = Spacing.md),
                    onLongClick = if (selectable) {
                        { onBatch(BatchEvent.Toggle(task.id)) }
                    } else {
                        null
                    },
                    selected = task.id in batch.selected
                )
            }
            item(key = "footer", contentType = "footer") { FreshnessFooter(state.freshness) }
        }
    }
}

@Composable
private fun Title(state: TasksUiState.Content?) {
    Column(Modifier.fillMaxWidth().padding(start = Spacing.lg, end = Spacing.lg, top = Spacing.lg)) {
        AppText(stringResource(R.string.tasks_title), style = AppTheme.type.pageTitleCompact)
        if (state != null) {
            AppText(
                stringResource(R.string.tasks_totals, state.totals.open, state.totals.done),
                style = AppTheme.type.secondary,
                color = AppTheme.colors.ink3
            )
        }
    }
}

@Composable
private fun Controls(state: TasksUiState.Content, onEvent: (TasksUiEvent) -> Unit) {
    Column(Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm)) {
        TabStrip(
            tabs = state.tabs.map { TabItem(it.tab.name, stringResource(it.tab.label()), it.count) },
            selectedKey = state.query.tab.name,
            onSelect = { onEvent(TasksUiEvent.SelectTab(TaskTab.valueOf(it))) }
        )
        AppTextField(
            value = state.query.text,
            onValueChange = { onEvent(TasksUiEvent.FilterChanged(it)) },
            modifier = Modifier.padding(top = Spacing.md),
            placeholder = stringResource(R.string.tasks_filter_placeholder)
        )
        Row(
            Modifier.fillMaxWidth().padding(top = Spacing.sm),
            verticalAlignment = Alignment.CenterVertically
        ) {
            AppText(stringResource(R.string.tasks_show_done), modifier = Modifier.weight(1f))
            AppSwitch(state.query.showDone, { onEvent(TasksUiEvent.ShowDoneChanged(it)) })
        }
    }
}

@Composable
private fun EmptyRows(hasAnyTasks: Boolean) {
    if (hasAnyTasks) {
        EmptyState(stringResource(R.string.tasks_empty_title), body = stringResource(R.string.tasks_empty_body))
    } else {
        EmptyState(
            stringResource(R.string.tasks_empty_fresh_title),
            body = stringResource(R.string.tasks_empty_fresh_body)
        )
    }
}

private fun TaskTab.label(): Int = when (this) {
    TaskTab.ALL_OPEN -> R.string.tasks_tab_all_open
    TaskTab.OVERDUE -> R.string.tasks_tab_overdue
    TaskTab.DUE_TODAY -> R.string.tasks_tab_due_today
    TaskTab.WAITING -> R.string.tasks_tab_waiting
    TaskTab.NO_DUE -> R.string.tasks_tab_no_due
}
