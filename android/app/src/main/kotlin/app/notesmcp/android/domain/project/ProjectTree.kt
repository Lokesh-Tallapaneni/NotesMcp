package app.notesmcp.android.domain.project

import app.notesmcp.android.domain.model.ProjectSummary
import java.util.Locale

/** One project in tree order: how deep it sits and its full path ("Payments / Ledger / Refunds"). */
data class ProjectNode(val project: ProjectSummary, val depth: Int, val path: String)

/** Projects as a tree. Same-named sub-projects are told apart by their full path, in every picker and chip. */
object ProjectTree {
    const val SEPARATOR = " / "

    /** The one way a project is labelled for a person: its names from the top, "Payments / Ledger / Refunds". */
    fun label(names: List<String>): String = names.joinToString(SEPARATOR)

    /** The longest project name the server accepts, as for item titles. */
    const val MAX_NAME = 200

    /**
     * Parents before their children, siblings by name. A project whose parent is missing (archived or not listed)
     * is shown at the top level; a parent loop is cut where it repeats, so every project appears exactly once.
     */
    fun ordered(projects: List<ProjectSummary>): List<ProjectNode> {
        val ids = projects.mapTo(mutableSetOf()) { it.id }
        val children = projects.groupBy { p -> p.parentId?.takeIf { it in ids && it != p.id } }
            .mapValues { (_, kids) -> kids.sortedBy { it.name.lowercase(Locale.ROOT) } }
        val out = mutableListOf<ProjectNode>()
        val seen = mutableSetOf<String>()
        // Depth-first with an explicit stack: children are pushed in reverse so they come out in name order.
        val stack = ArrayDeque(children[null].orEmpty().reversed().map { ProjectNode(it, 0, label(listOf(it.name))) })
        while (stack.isNotEmpty()) {
            val node = stack.removeLast()
            if (!seen.add(node.project.id)) continue
            out += node
            children[node.project.id].orEmpty().reversed().forEach {
                stack.addLast(ProjectNode(it, node.depth + 1, label(listOf(node.path, it.name))))
            }
        }
        // Anything only reachable through a loop still gets listed, at the top.
        projects.filter { it.id !in seen }.sortedBy { it.name.lowercase(Locale.ROOT) }
            .forEach { out += ProjectNode(it, 0, label(listOf(it.name))) }
        return out
    }

    /**
     * The one project a typed "project:" word names, by name or by path ("Work/API"); case, spaces, dashes and
     * underscores do not count. Two projects with that name match neither, so an item is never filed by a guess.
     */
    fun match(word: String, projects: List<ProjectSummary>): ProjectSummary? {
        val want = key(word.replace(PATH_STEP, "/"))
        val hits = ordered(projects.filterNot { it.archived }).filter { node ->
            key(node.project.name) == want || key(node.path.replace(SEPARATOR, "/")) == want
        }
        return hits.singleOrNull()?.project
    }

    private val PATH_STEP = Regex("\\s*/\\s*")
    private val IGNORED = Regex("[\\s_-]+")

    private fun key(text: String) = text.lowercase(Locale.ROOT).replace(IGNORED, "")

    /** The full path of [id], or null when it is not in [projects]. */
    fun pathOf(id: String?, projects: List<ProjectSummary>): String? =
        id?.let { wanted -> ordered(projects).firstOrNull { it.project.id == wanted }?.path }

    /** [id]'s ancestors, top first (for a breadcrumb); empty for a top-level or unknown project. */
    fun ancestors(id: String, projects: List<ProjectSummary>): List<ProjectSummary> {
        val byId = projects.associateBy { it.id }
        val chain = mutableListOf<ProjectSummary>()
        var parent = byId[id]?.parentId
        while (parent != null && chain.none { it.id == parent } && parent != id) {
            val next = byId[parent] ?: break
            chain += next
            parent = next.parentId
        }
        return chain.reversed()
    }

    /** Where [id] may be moved: anywhere except itself and its own descendants (that would make a loop). */
    fun moveTargets(id: String, projects: List<ProjectSummary>): List<ProjectNode> {
        val nodes = ordered(projects)
        val own = nodes.firstOrNull { it.project.id == id }?.path ?: return nodes
        return nodes.filter { it.project.id != id && !it.path.startsWith(own + SEPARATOR) }
    }

    /**
     * The active project under [parentId] (null: top level) already named [name], compared trimmed and in any case as
     * the server does; [except] is the project being renamed or moved, which never blocks itself.
     */
    fun siblingNamed(
        name: String,
        parentId: String?,
        projects: List<ProjectSummary>,
        except: String? = null
    ): ProjectSummary? {
        val wanted = name.trim().lowercase(Locale.ROOT)
        if (wanted.isEmpty()) return null
        return projects.firstOrNull {
            !it.archived &&
                it.id != except &&
                it.parentId == parentId &&
                it.name.trim().lowercase(Locale.ROOT) == wanted
        }
    }

    /** Nodes whose path contains every word of [query] (any case); recently used ids first. */
    fun search(nodes: List<ProjectNode>, query: String, recentIds: List<String>): List<ProjectNode> {
        val words = query.lowercase(Locale.ROOT).split(' ').filter { it.isNotBlank() }
        val matching = nodes.filter { node -> words.all { it in node.path.lowercase(Locale.ROOT) } }
        val recent = recentIds.distinct().mapNotNull { id -> matching.firstOrNull { it.project.id == id } }
        return recent + matching.filter { it !in recent }
    }
}
