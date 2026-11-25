package app.notesmcp.android.ui.feature.map

import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.Graph
import app.notesmcp.android.domain.model.GraphNode
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.task.GraphViews
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.tokens.Spacing

private fun GraphNode.itemStatus(): ItemStatus = when (status) {
    TaskStatus.DONE -> ItemStatus.DONE
    TaskStatus.OVERDUE -> ItemStatus.OVERDUE
    TaskStatus.WAITING -> ItemStatus.WAITING
    else -> ItemStatus.OPEN
}

/** The dependency map as a list: each task that holds others up, with the tasks waiting on it underneath. */
@Composable
fun MapRoute(viewModel: ResourceViewModel<Graph>, onOpen: (String) -> Unit, modifier: Modifier = Modifier) {
    ResourceRoute(viewModel, stringResource(R.string.map_title), modifier) { graph -> mapRows(graph, onOpen) }
}

/** A task blocked by two others sits under both, so its key carries the blocker's place in the list too. */
internal fun LazyListScope.mapRows(graph: Graph, onOpen: (String) -> Unit) {
    val groups = GraphViews.blockers(graph)
    if (groups.isEmpty()) {
        item(key = "empty") {
            EmptyState(stringResource(R.string.map_empty), body = stringResource(R.string.map_empty_body))
        }
    }
    groups.forEachIndexed { place, group ->
        item(key = "blocker:${group.blocker.id}") {
            SectionHeader(group.blocker.title, count = stringResource(R.string.map_holds_up, group.blocked.size))
        }
        items(group.blocked.size, key = { "blocked:$place:${group.blocked[it].id}" }, contentType = { "blocked" }) {
            val node = group.blocked[it]
            ListRow(
                RowContent(node.title, node.itemStatus(), source = node.source),
                { onOpen(node.id) },
                Modifier.padding(horizontal = Spacing.md)
            )
        }
    }
}

/** Tasks nested under their parents. */
@Composable
fun TreeRoute(viewModel: ResourceViewModel<Graph>, onOpen: (String) -> Unit, modifier: Modifier = Modifier) {
    ResourceRoute(viewModel, stringResource(R.string.tree_title), modifier) { graph -> treeRows(graph, onOpen) }
}

internal fun LazyListScope.treeRows(graph: Graph, onOpen: (String) -> Unit) {
    val rows = GraphViews.tree(graph)
    if (rows.isEmpty()) item(key = "empty") { EmptyState(stringResource(R.string.tree_empty)) }
    items(rows.size, key = { "node:${rows[it].node.id}" }, contentType = { "node" }) { index ->
        val row = rows[index]
        ListRow(
            RowContent(row.node.title, row.node.itemStatus(), source = row.node.source),
            { onOpen(row.node.id) },
            Modifier.padding(start = Spacing.md + Spacing.xl * row.depth, end = Spacing.md)
        )
    }
}
