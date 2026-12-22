package app.notesmcp.android.ui.feature.map

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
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
import app.notesmcp.android.domain.model.Graph
import app.notesmcp.android.domain.model.GraphNode
import app.notesmcp.android.domain.model.MapCluster
import app.notesmcp.android.domain.model.MapOverview
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.project.ProjectTree
import app.notesmcp.android.domain.task.GraphLayouts
import app.notesmcp.android.domain.task.GraphViews
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.PageHeader
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.WhileVisible
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.components.SegmentedControl
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

internal fun GraphNode.itemStatus(): ItemStatus = when (status) {
    TaskStatus.DONE -> ItemStatus.DONE
    TaskStatus.OVERDUE -> ItemStatus.OVERDUE
    TaskStatus.WAITING -> ItemStatus.WAITING
    else -> ItemStatus.OPEN
}

/**
 * The dependency map as a list: each task that holds others up, with the tasks waiting on it underneath. A map too
 * large for one list shows project clusters instead, each opened on its own ([onOpenCluster]).
 */
@Composable
fun MapRoute(
    viewModel: ResourceViewModel<MapOverview>,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier,
    onOpenCluster: (MapCluster) -> Unit = {}
) {
    var graphMode by rememberSaveable { mutableStateOf(false) }
    val state by viewModel.state.collectAsStateWithLifecycle()
    val graph = ((state as? ResourceState.Content)?.value as? MapOverview.Board)?.graph
        ?.takeIf { GraphViews.blockers(it).isNotEmpty() }
    // The graph gets the whole area under the switch, outside the scrolling list, so a drag always moves the graph.
    if (graphMode && graph != null) {
        WhileVisible(viewModel) { viewModel.keepFresh() }
        MapGraphPage(graph, { graphMode = it }, onOpen, modifier)
        return
    }
    ResourceRoute(viewModel, stringResource(R.string.map_title), modifier) { overview ->
        when (overview) {
            is MapOverview.Board -> mapBoard(overview.graph, { graphMode = it }, onOpen)
            is MapOverview.Clusters -> clusterRows(overview, onOpenCluster)
        }
    }
}

/**
 * The graph view: title, the List or Graph switch with the zoom buttons at its end (as the web puts its zoom bar above
 * the map), then the graph filling the rest; the buttons never cover a task.
 */
@Composable
private fun MapGraphPage(graph: Graph, onMode: (Boolean) -> Unit, onOpen: (String) -> Unit, modifier: Modifier) {
    val layout = remember(graph) { GraphLayouts.layered(graph) }
    val view = rememberGraphViewState()
    Box(modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        Column(Modifier.widthIn(max = Sizes.contentMaxWidth).fillMaxSize()) {
            PageHeader(stringResource(R.string.map_title))
            Row(Modifier.fillMaxWidth().padding(end = Spacing.md), verticalAlignment = Alignment.CenterVertically) {
                MapViewSwitch(graphMode = true, onMode)
                Spacer(Modifier.weight(1f))
                GraphZoomControls(view)
            }
            GraphCanvas(layout, onOpen, Modifier.weight(1f).fillMaxWidth(), view)
        }
    }
}

@Composable
private fun MapViewSwitch(graphMode: Boolean, onMode: (Boolean) -> Unit) {
    SegmentedControl(
        listOf(
            VIEW_LIST to stringResource(R.string.map_view_list),
            VIEW_GRAPH to stringResource(R.string.map_view_graph)
        ),
        if (graphMode) VIEW_GRAPH else VIEW_LIST,
        { onMode(it == VIEW_GRAPH) },
        Modifier.padding(horizontal = Spacing.md, vertical = Spacing.sm)
    )
}

/** One cluster of a large map, as the same list. */
@Composable
fun MapClusterRoute(
    viewModel: ResourceViewModel<Graph>,
    title: String,
    /** The cluster's project ("none" for no project): items from elsewhere that it waits on are marked. */
    homeProject: String?,
    onOpen: (String) -> Unit,
    onBack: () -> Unit,
    modifier: Modifier = Modifier
) {
    ResourceRoute(viewModel, title, modifier, onBack = onBack) { graph ->
        mapRows(graph, onOpen, ClusterScope(homeProject))
    }
}

/** The map as the list, with the switch to the graph when there is something to draw. */
internal fun LazyListScope.mapBoard(graph: Graph, onMode: (Boolean) -> Unit, onOpen: (String) -> Unit) {
    if (GraphViews.blockers(graph).isNotEmpty()) {
        item(key = "view-switch", contentType = "switch") { MapViewSwitch(graphMode = false, onMode) }
    }
    mapRows(graph, onOpen)
}

private const val VIEW_LIST = "list"
private const val VIEW_GRAPH = "graph"

internal fun LazyListScope.clusterRows(overview: MapOverview.Clusters, onOpenCluster: (MapCluster) -> Unit) {
    item(key = "clusters-note", contentType = "note") {
        MutedText(pluralStringResource(R.plurals.map_clusters_note, overview.total, overview.total))
    }
    items(overview.clusters.size, key = { "cluster:${overview.clusters[it].projectId}" }, contentType = { "cluster" }) {
        val cluster = overview.clusters[it]
        val meta = buildList {
            add(pluralStringResource(R.plurals.map_cluster_items, cluster.items, cluster.items))
            if (cluster.blocked > 0) add(stringResource(R.string.map_cluster_blocked, cluster.blocked))
            if (cluster.overdue > 0) add(stringResource(R.string.map_cluster_overdue, cluster.overdue))
        }
        ListRow(
            RowContent(
                cluster.path,
                ItemStatus.OPEN,
                meta = meta,
                iconRes = R.drawable.ic_projects,
                titleSeparator = ProjectTree.SEPARATOR
            ),
            { onOpenCluster(cluster) },
            Modifier.padding(horizontal = Spacing.md)
        )
    }
}

/** A task blocked by two others sits under both, so its key carries the blocker's place in the list too. */
internal fun LazyListScope.mapRows(graph: Graph, onOpen: (String) -> Unit, scope: ClusterScope? = null) {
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
            // A project's map also lists what its tasks wait on in other projects; say so on those rows.
            val elsewhere = scope != null && node.projectId != scope.projectId
            ListRow(
                RowContent(
                    node.title,
                    node.itemStatus(),
                    meta = if (elsewhere) listOf(stringResource(R.string.map_other_project)) else emptyList(),
                    source = node.source
                ),
                { onOpen(node.id) },
                Modifier.padding(horizontal = Spacing.md)
            )
        }
    }
}

/** A cluster page's project (null: no project); rows from any other project are marked. */
data class ClusterScope(val projectId: String?)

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
