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
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.res.stringResource
import androidx.core.os.ConfigurationCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.ui.common.ErrorState
import app.notesmcp.android.ui.common.FreshnessFooter
import app.notesmcp.android.ui.common.LoadingRows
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
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale

/** Stateful wrapper: collects the view model and keeps the data fresh while the screen is visible. */
@Composable
fun TodayRoute(viewModel: TodayViewModel, onOpenItem: (String) -> Unit, modifier: Modifier = Modifier) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    WhileVisible(viewModel) { viewModel.keepFresh() }
    TodayScreen(state, viewModel::onEvent, modifier, onOpenItem)
}

@Composable
fun TodayScreen(
    state: TodayUiState,
    onEvent: (TodayUiEvent) -> Unit,
    modifier: Modifier = Modifier,
    onOpenItem: (String) -> Unit = {}
) {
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
                    item {
                        EmptyState(
                            title = stringResource(R.string.today_empty_all_title),
                            body = stringResource(R.string.today_empty_all_body)
                        )
                    }
                    item { FreshnessFooter(state.freshness) }
                }
                is TodayUiState.Content -> Refreshable(state.refreshing, onEvent) {
                    contentItems(state, onEvent, onOpenItem)
                }
            }
        }
    }
}

@Composable
private fun Refreshable(
    refreshing: Boolean,
    onEvent: (TodayUiEvent) -> Unit,
    content: LazyListScope.() -> Unit
) {
    PullToRefreshBox(refreshing = refreshing, onRefresh = { onEvent(TodayUiEvent.Refresh) }) {
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = Spacing.xxl), content = content)
    }
}

private fun LazyListScope.contentItems(
    state: TodayUiState.Content,
    onEvent: (TodayUiEvent) -> Unit,
    onOpenItem: (String) -> Unit
) {
    item(key = "header", contentType = "header") { Header(state.date) }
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
    section("act", R.string.today_act_now, state.actNow, R.string.today_empty_act, onOpenItem, showCount = true)
    section("hold", R.string.today_holding, state.holdingUp, R.string.today_empty_hold, onOpenItem)
    section("week", R.string.today_rest_of_week, state.restOfWeek, R.string.today_empty_week, onOpenItem)
    if (state.backFromSnooze.isNotEmpty()) {
        section(
            "snooze",
            R.string.today_back_from_snooze,
            state.backFromSnooze,
            null,
            onOpenItem
        )
    }
    item(key = "footer", contentType = "footer") { FreshnessFooter(state.freshness) }
}

private fun LazyListScope.section(
    key: String,
    title: Int,
    tasks: List<TaskSummary>,
    emptyText: Int?,
    onOpenItem: (String) -> Unit,
    showCount: Boolean = false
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
    items(tasks.size, key = { "$key-${tasks[it].id}" }, contentType = { "task" }) { index ->
        ListRow(tasks[index].toRowContent(), onClick = {
            onOpenItem(tasks[index].id)
        }, modifier = Modifier.padding(horizontal = Spacing.md))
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
