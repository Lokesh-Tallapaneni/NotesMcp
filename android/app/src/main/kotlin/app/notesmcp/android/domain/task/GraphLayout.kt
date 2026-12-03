package app.notesmcp.android.domain.task

import app.notesmcp.android.domain.model.Graph
import app.notesmcp.android.domain.model.GraphNode

/** Where one task sits on the dependency graph: [column] 0 is a task nothing blocks, [row] counts down its column. */
data class GraphPlacement(val node: GraphNode, val column: Int, val row: Int)

/** The graph in columns, blockers on the left; [edges] are (blocker, blocked) id pairs between placed tasks. */
data class GraphLayout(val placements: List<GraphPlacement>, val edges: List<Pair<String, String>>) {
    val columns: Int get() = (placements.maxOfOrNull { it.column } ?: -1) + 1
    val rows: Int get() = (placements.maxOfOrNull { it.row } ?: -1) + 1
}

object GraphLayouts {
    /**
     * Only tasks that take part in a dependency are placed (the same set the list shows), each one column to the right
     * of the furthest task that blocks it. A cycle in the data cannot loop: tasks left in one go after the rest.
     * Rows follow the average row of a task's blockers so edges cross less; the input order breaks ties.
     */
    fun layered(graph: Graph): GraphLayout {
        val byId = graph.nodes.associateBy { it.id }
        val edges = graph.blocks.filter { (from, to) -> from in byId && to in byId && from != to }.distinct()
        val inGraph = edges.flatMap { listOf(it.first, it.second) }.toSet()
        val ordered = graph.nodes.filter { it.id in inGraph }
        val blockersOf = edges.groupBy({ it.second }, { it.first })
        val blockedBy = edges.groupBy({ it.first }, { it.second })

        val column = columnsOf(ordered, blockersOf, blockedBy)
        val rowOf = mutableMapOf<String, Int>()
        val byColumn = ordered.groupBy { column.getValue(it.id) }.toSortedMap()
        byColumn.forEach { (col, nodes) ->
            val sorted = if (col == 0) {
                nodes
            } else {
                nodes.sortedBy { node ->
                    val above = blockersOf[node.id].orEmpty().mapNotNull { rowOf[it] }
                    if (above.isEmpty()) Double.MAX_VALUE else above.average()
                }
            }
            sorted.forEachIndexed { row, node -> rowOf[node.id] = row }
        }
        val placements = ordered.map { GraphPlacement(it, column.getValue(it.id), rowOf.getValue(it.id)) }
        return GraphLayout(placements, edges)
    }

    /** Gives [next] a column of at least [atLeast], counts one blocker as placed; true when none are left. */
    private fun release(
        next: String,
        atLeast: Int,
        column: MutableMap<String, Int>,
        waiting: MutableMap<String, Int>
    ): Boolean {
        column[next] = maxOf(column[next] ?: 0, atLeast)
        waiting[next] = waiting.getValue(next) - 1
        return waiting.getValue(next) == 0
    }

    private fun columnsOf(
        nodes: List<GraphNode>,
        blockersOf: Map<String, List<String>>,
        blockedBy: Map<String, List<String>>
    ): Map<String, Int> {
        val column = mutableMapOf<String, Int>()
        val waiting = nodes.associate { it.id to blockersOf[it.id].orEmpty().size }.toMutableMap()
        val ready = ArrayDeque(nodes.filter { waiting.getValue(it.id) == 0 }.map { it.id })
        ready.forEach { column[it] = 0 }
        while (ready.isNotEmpty()) {
            val id = ready.removeFirst()
            blockedBy[id].orEmpty().filter {
                release(it, column.getValue(id) + 1, column, waiting)
            }.forEach(ready::addLast)
        }
        val after = (column.values.maxOrNull() ?: -1) + 1
        nodes.filter { it.id !in column }.forEach { column[it.id] = after }
        return column
    }
}
