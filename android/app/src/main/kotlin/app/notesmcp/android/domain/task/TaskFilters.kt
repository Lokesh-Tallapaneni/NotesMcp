package app.notesmcp.android.domain.task

import app.notesmcp.android.domain.format.dueDay
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import java.time.LocalDate
import java.time.ZoneId
import java.util.Locale

/** The tabs of the Tasks screen (spec 9.3). [wire] is the name a saved view stores. */
enum class TaskTab(val wire: String) {
    ALL_OPEN("all"),
    OVERDUE("overdue"),
    DUE_TODAY("today"),
    WAITING("waiting"),
    NO_DUE("nodue")
}

/** How the list is split into sections. */
enum class TaskGroup(val wire: String) { NONE("none"), PROJECT("project"), STATUS("status"), DUE("due") }

/** How the tasks are ordered inside the list or a section. */
enum class TaskOrder(val wire: String) { DEFAULT("default"), DUE("due"), PRIORITY("priority"), TITLE("title") }

/** What the user chose: a tab, the filter text, "Show done", how to group and how to order. */
data class TaskQuery(
    val tab: TaskTab = TaskTab.ALL_OPEN,
    val text: String = "",
    val showDone: Boolean = false,
    val group: TaskGroup = TaskGroup.NONE,
    val order: TaskOrder = TaskOrder.DEFAULT,
    /** Only tasks assigned to the signed-in person. */
    val mine: Boolean = false,
    /** Asked for a board of To do, Doing and Done; it shows only while grouped by status, as on the web. */
    val board: Boolean = false
) {
    val onBoard: Boolean get() = board && group == TaskGroup.STATUS
}

/** Counts shown in the header ("N open · N done"); [listed] is how many open rows the phone actually holds. */
data class TaskTotals(val open: Int, val done: Int, val listed: Int = open)

/**
 * What the server said about the whole list: how many done tasks exist, whether it left rows out, and (newer servers)
 * the open count of every tab, counted over all rows.
 */
data class TaskListLimits(
    val doneTotal: Int,
    val truncated: Boolean,
    val tabCounts: Map<TaskTab, Int> = emptyMap(),
    /** Open tasks the server holds in all (paging servers); null when it does not say. */
    val openTotal: Int? = null,
    /** More open tasks can be loaded page by page ("Load more"). */
    val moreOpen: Boolean = false
) {
    /** The server's counts stand in for the phone's only when the list is cut; otherwise the rows are exact. */
    val serverCounts: Map<TaskTab, Int> get() = if (truncated) tabCounts else emptyMap()
}

/**
 * What the Tasks list asks the server: the filter text, and the tab and "assigned to me" once the saved list is cut
 * off at the page size (the saved rows then cannot answer them).
 */
data class TaskServerQuery(val text: String, val tab: TaskTab = TaskTab.ALL_OPEN, val mine: Boolean = false)

/**
 * The server's answer to a [TaskServerQuery] (`tasks/view?q=&tab=&assignee=`): the matching rows read so far, how many
 * match in all, the open count per tab for those matches, and where the next page starts.
 */
data class TaskSearchPage(
    val text: String,
    val rows: List<TaskSummary>,
    val total: Int,
    val tabCounts: Map<TaskTab, Int>,
    val nextCursor: String?,
    val tab: TaskTab = TaskTab.ALL_OPEN,
    val mine: Boolean = false
) {
    val asked: TaskServerQuery get() = TaskServerQuery(text, tab, mine)
}

/** Tab, text and count rules for the Tasks screen. Pure, so every rule is unit tested. */
object TaskFilters {
    /**
     * What to ask the server for [query], or null when the saved rows answer it: text always goes to the server; the
     * tab and "mine" only when the saved list is [truncated].
     */
    fun serverQuery(query: TaskQuery, truncated: Boolean): TaskServerQuery? {
        val text = query.text.trim()
        val tab = if (truncated) query.tab else TaskTab.ALL_OPEN
        val mine = truncated && query.mine
        return if (text.isEmpty() && tab == TaskTab.ALL_OPEN && !mine) null else TaskServerQuery(text, tab, mine)
    }

    /**
     * Tasks for [query]. Done tasks follow the open ones, and only appear on All open with Show done on. Due days are
     * read in [zone], the server's, like [today].
     */
    fun apply(
        tasks: List<TaskSummary>,
        query: TaskQuery,
        today: LocalDate,
        zone: ZoneId? = null,
        myName: String? = null
    ): List<TaskSummary> {
        val tokens = tokensOf(query.text)
        val matching = tasks.filter {
            inTab(it, query.tab, today, query.showDone, zone) &&
                matches(it, tokens) &&
                (!query.mine || it.isMine(myName))
        }
        return ordered(matching, query.order, zone).sortedBy { it.done }
    }

    private fun ordered(tasks: List<TaskSummary>, order: TaskOrder, zone: ZoneId?): List<TaskSummary> = when (order) {
        TaskOrder.DEFAULT -> tasks
        TaskOrder.DUE -> tasks.sortedWith(compareBy(nullsLast()) { dueDay(it.dueAt, zone) })
        TaskOrder.PRIORITY -> tasks.sortedWith(compareBy(nullsLast()) { it.priority?.ordinal })
        TaskOrder.TITLE -> tasks.sortedBy { it.title.lowercase(Locale.ROOT) }
    }

    /**
     * How many open tasks each tab holds, ignoring the text filter, so counts do not jump while typing. When the
     * server cut the list, its own counts ([TaskListLimits.serverCounts]) are used: the rows here are only part.
     */
    fun tabCounts(
        tasks: List<TaskSummary>,
        today: LocalDate,
        zone: ZoneId? = null,
        limits: TaskListLimits? = null
    ): Map<TaskTab, Int> {
        val server = limits?.serverCounts.orEmpty()
        return TaskTab.entries.associateWith { tab ->
            server[tab] ?: tasks.count { inTab(it, tab, today, includeDone = false, zone) }
        }
    }

    /** Done and (for a cut list) open counts come from the server's totals when known. */
    fun totals(tasks: List<TaskSummary>, limits: TaskListLimits? = null): TaskTotals {
        val listed = tasks.count { !it.done }
        return TaskTotals(
            open = limits?.serverCounts?.get(TaskTab.ALL_OPEN) ?: listed,
            done = limits?.doneTotal ?: tasks.count { it.done },
            listed = listed
        )
    }

    private fun inTab(
        task: TaskSummary,
        tab: TaskTab,
        today: LocalDate,
        includeDone: Boolean,
        zone: ZoneId?
    ): Boolean {
        if (task.done) return includeDone && tab == TaskTab.ALL_OPEN
        return when (tab) {
            TaskTab.ALL_OPEN -> true
            TaskTab.OVERDUE -> task.status == TaskStatus.OVERDUE
            TaskTab.DUE_TODAY -> dueDay(task.dueAt, zone) == today
            TaskTab.WAITING -> task.status == TaskStatus.WAITING
            TaskTab.NO_DUE -> task.dueAt.isNullOrBlank()
        }
    }

    private fun tokensOf(text: String): List<String> =
        text.trim().lowercase(Locale.ROOT).split(Regex("\\s+")).filter { it.isNotEmpty() }

    /** Every word must match: "#tag" the tags, any other word the title or the project name. */
    private fun matches(task: TaskSummary, tokens: List<String>): Boolean = tokens.all { token ->
        if (token.startsWith("#")) {
            val wanted = token.removePrefix("#")
            wanted.isNotEmpty() && task.tags.any { it.lowercase(Locale.ROOT).contains(wanted) }
        } else {
            task.title.lowercase(Locale.ROOT).contains(token) ||
                task.projectName?.lowercase(Locale.ROOT)?.contains(token) == true
        }
    }
}
