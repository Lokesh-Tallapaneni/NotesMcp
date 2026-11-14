package app.notesmcp.android.domain.task

import app.notesmcp.android.domain.format.dueDay
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import java.time.LocalDate
import java.util.Locale

/** The tabs of the Tasks screen (spec 9.3). */
enum class TaskTab { ALL_OPEN, OVERDUE, DUE_TODAY, WAITING, NO_DUE }

/** What the user chose: a tab, the filter box text and the "Show done" switch. */
data class TaskQuery(val tab: TaskTab = TaskTab.ALL_OPEN, val text: String = "", val showDone: Boolean = false)

/** Counts shown in the header ("N open · N done"). */
data class TaskTotals(val open: Int, val done: Int)

/** Tab, text and count rules for the Tasks screen. Pure, so every rule is unit tested. */
object TaskFilters {
    /** Tasks for [query]. Done tasks follow the open ones, and only appear on All open with Show done on. */
    fun apply(tasks: List<TaskSummary>, query: TaskQuery, today: LocalDate): List<TaskSummary> {
        val tokens = tokensOf(query.text)
        val matching = tasks.filter { inTab(it, query.tab, today, query.showDone) && matches(it, tokens) }
        return matching.sortedBy { it.done }
    }

    /** How many open tasks each tab holds, ignoring the text filter, so counts do not jump while typing. */
    fun tabCounts(tasks: List<TaskSummary>, today: LocalDate): Map<TaskTab, Int> =
        TaskTab.entries.associateWith { tab -> tasks.count { inTab(it, tab, today, includeDone = false) } }

    fun totals(tasks: List<TaskSummary>): TaskTotals =
        TaskTotals(open = tasks.count { !it.done }, done = tasks.count { it.done })

    private fun inTab(task: TaskSummary, tab: TaskTab, today: LocalDate, includeDone: Boolean): Boolean {
        if (task.done) return includeDone && tab == TaskTab.ALL_OPEN
        return when (tab) {
            TaskTab.ALL_OPEN -> true
            TaskTab.OVERDUE -> task.status == TaskStatus.OVERDUE
            TaskTab.DUE_TODAY -> dueDay(task.dueAt) == today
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
