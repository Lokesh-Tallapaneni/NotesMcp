package app.notesmcp.android.domain.task

import app.notesmcp.android.domain.model.Graph
import app.notesmcp.android.domain.model.GraphNode

/** One row of the Tree: a task and how deep it sits under its parents. */
data class TreeRow(val node: GraphNode, val depth: Int)

/** A task that holds others up, with the tasks waiting on it. */
data class BlockerGroup(val blocker: GraphNode, val blocked: List<GraphNode>)

object GraphViews {
    /**
     * Parents before their children, children indented. A task whose parent is not in the graph (archived, or
     * hidden) is shown at the top level. A cycle in the data cannot loop: each task is drawn once.
     */
    fun tree(graph: Graph): List<TreeRow> {
        val byId = graph.nodes.associateBy { it.id }
        val children = graph.nodes.filter { it.parentId != null && it.parentId in byId }.groupBy { it.parentId }
        val roots = graph.nodes.filter { it.parentId == null || it.parentId !in byId }
        val seen = mutableSetOf<String>()
        val rows = mutableListOf<TreeRow>()

        fun visit(node: GraphNode, depth: Int) {
            if (!seen.add(node.id)) return
            rows += TreeRow(node, depth)
            children[node.id].orEmpty().forEach { visit(it, depth + 1) }
        }
        roots.forEach { visit(it, 0) }
        graph.nodes.filter { it.id !in seen }.forEach { visit(it, 0) }
        return rows
    }

    /** Blockers with the most waiting tasks first. Pairs that name a task not in the graph are skipped. */
    fun blockers(graph: Graph): List<BlockerGroup> {
        val byId = graph.nodes.associateBy { it.id }
        return graph.blocks
            .mapNotNull { (blocker, blocked) -> if (blocker in byId && blocked in byId) blocker to blocked else null }
            .groupBy({ it.first }, { it.second })
            .map { (blocker, blocked) -> BlockerGroup(byId.getValue(blocker), blocked.map { byId.getValue(it) }) }
            .sortedByDescending { it.blocked.size }
    }
}
