package app.notesmcp.android.ui.feature.map

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.Graph
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.ui.common.LoadingRows
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.WhileVisible
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppIcon
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.Banner
import app.notesmcp.android.ui.designsystem.components.BannerTone
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.PullToRefreshBox
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.components.TouchTarget
import app.notesmcp.android.ui.designsystem.components.asHeading
import app.notesmcp.android.ui.designsystem.components.listContentPadding
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/**
 * The Tree a level at a time from the server: items with children first, each opened on demand, 200 per page with
 * "N more"; top-level items without children sit behind "No parent". Offline or on an older server, the saved whole
 * tree is shown as before ([fallback]).
 */
@Composable
fun PagedTreeRoute(
    viewModel: TreeViewModel,
    fallback: ResourceViewModel<Graph>,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val refreshing by viewModel.refreshing.collectAsStateWithLifecycle()
    WhileVisible(viewModel) { viewModel.refreshIfStale() }
    when (val current = state) {
        TreeUiState.Fallback -> TreeRoute(fallback, onOpen, modifier)
        is TreeUiState.Failed -> Column(modifier.fillMaxSize()) {
            TreeTitle()
            Banner(
                current.error.message(),
                tone = BannerTone.ERROR,
                modifier = Modifier.padding(Spacing.lg),
                actionLabel = stringResource(R.string.banner_action_retry),
                onAction = viewModel::retry
            )
        }
        TreeUiState.Loading -> Column(modifier.fillMaxSize()) {
            TreeTitle()
            LoadingRows()
        }
        is TreeUiState.Paged -> PullToRefreshBox(refreshing, viewModel::refresh, modifier.fillMaxSize()) {
            LazyColumn(Modifier.fillMaxSize(), contentPadding = listContentPadding()) {
                item(key = "title", contentType = "title") { TreeTitle(refreshing, viewModel::refresh) }
                current.error?.let { error ->
                    item(key = "error", contentType = "banner") {
                        Banner(error.message(), tone = BannerTone.ERROR, modifier = Modifier.padding(Spacing.lg))
                    }
                }
                if (current.lines.isEmpty()) item(key = "empty") { EmptyState(stringResource(R.string.tree_empty)) }
                treeLines(current, viewModel, onOpen)
            }
        }
    }
}

@Composable
private fun TreeTitle(refreshing: Boolean = false, onRefresh: (() -> Unit)? = null) {
    Row(
        Modifier.fillMaxWidth().padding(start = Spacing.lg, end = Spacing.md, top = Spacing.lg, bottom = Spacing.sm),
        verticalAlignment = Alignment.CenterVertically
    ) {
        AppText(
            stringResource(R.string.tree_title),
            Modifier.weight(1f).asHeading(),
            style = AppTheme.type.pageTitleCompact
        )
        if (onRefresh != null) {
            AppButton(
                stringResource(R.string.action_refresh),
                onRefresh,
                style = ButtonStyle.LINK,
                loading = refreshing
            )
        }
    }
}

private fun LazyListScope.treeLines(state: TreeUiState.Paged, viewModel: TreeViewModel, onOpen: (String) -> Unit) {
    items(state.lines.size, key = { lineKey(state.lines[it]) }, contentType = { state.lines[it]::class }) { index ->
        when (val line = state.lines[index]) {
            is TreeLine.Node -> NodeLine(line, line.node.id in state.loading, { viewModel.toggle(line.node.id) }) {
                onOpen(line.node.id)
            }
            is TreeLine.More -> AppButton(
                pluralStringResource(R.plurals.tree_more, line.left, line.left),
                { viewModel.more(line.parent ?: ROOT_KEY) },
                Modifier.padding(start = Spacing.lg + Spacing.xl * line.depth),
                style = ButtonStyle.LINK,
                loading = (line.parent ?: ROOT_KEY) in state.loading
            )
            is TreeLine.Loose -> ListRow(
                RowContent(
                    stringResource(R.string.tree_no_parent),
                    ItemStatus.OPEN,
                    meta = listOf(pluralStringResource(R.plurals.tree_items, line.count, line.count)),
                    iconRes = if (line.expanded) R.drawable.ic_chevron_down else R.drawable.ic_chevron_right
                ),
                { viewModel.toggle(LOOSE) },
                Modifier.padding(horizontal = Spacing.md)
            )
        }
    }
}

/** A "N more" row of the top level reads the next page of the root. */
private const val ROOT_KEY = "<root>"

// By path, not position: opening a line keeps every key below it, so rows keep their state and the scroll its place.
private fun lineKey(line: TreeLine): String = when (line) {
    is TreeLine.Node -> "node:${line.path}"
    is TreeLine.More -> "more:${line.path}"
    is TreeLine.Loose -> "loose"
}

@Composable
private fun NodeLine(line: TreeLine.Node, loading: Boolean, onToggle: () -> Unit, onOpen: () -> Unit) {
    val node = line.node
    Row(
        Modifier.fillMaxWidth().padding(start = Spacing.xl * line.depth),
        verticalAlignment = Alignment.CenterVertically
    ) {
        if (node.children > 0) {
            val label = pluralStringResource(
                if (line.expanded) R.plurals.tree_hide_children else R.plurals.tree_show_children,
                node.children,
                node.children
            )
            TouchTarget(onToggle, Modifier.semantics { contentDescription = label }) {
                Box(Modifier.size(Sizes.touchTarget), contentAlignment = Alignment.Center) {
                    AppIcon(
                        if (line.expanded) R.drawable.ic_chevron_down else R.drawable.ic_chevron_right,
                        tint = AppTheme.colors.ink2
                    )
                }
            }
        } else {
            Box(Modifier.size(Sizes.touchTarget))
        }
        val meta = buildList {
            if (node.totalBelow > 0) add(stringResource(R.string.tree_done_below, node.doneBelow, node.totalBelow))
            if (loading) add(stringResource(R.string.a11y_loading))
        }
        ListRow(
            RowContent(node.title, node.status.toItemStatus(), meta = meta, source = node.source),
            onOpen,
            Modifier.weight(1f).padding(end = Spacing.md)
        )
    }
}

private fun TaskStatus?.toItemStatus(): ItemStatus = when (this) {
    TaskStatus.DONE -> ItemStatus.DONE
    TaskStatus.OVERDUE -> ItemStatus.OVERDUE
    TaskStatus.WAITING -> ItemStatus.WAITING
    null -> ItemStatus.NOTE
    else -> ItemStatus.OPEN
}
