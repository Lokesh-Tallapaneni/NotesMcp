package app.notesmcp.android.domain.task

import app.notesmcp.android.domain.format.dueDay
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import java.time.LocalDate
import java.time.ZoneId

/** Open tasks with a due date, split into overdue, one group per coming day, and later. */
data class Upcoming(
    val overdue: List<TaskSummary>,
    val days: List<Pair<LocalDate, List<TaskSummary>>>,
    val later: List<TaskSummary>
) {
    val isEmpty: Boolean get() = overdue.isEmpty() && days.isEmpty() && later.isEmpty()
}

private const val WINDOW_DAYS = 14L

object UpcomingGroups {
    /**
     * [today] is the server's day, read in [zone] when given. Done tasks and tasks without a readable due date
     * are left out.
     */
    fun group(tasks: List<TaskSummary>, today: LocalDate, zone: ZoneId? = null): Upcoming {
        val dated = tasks.filter { !it.done }
            .mapNotNull { task -> dueDay(task.dueAt, zone)?.let { it to task } }
        val overdue = dated.filter { (day, task) -> task.status == TaskStatus.OVERDUE || day.isBefore(today) }
            .map { it.second }
        val rest = dated.filter { (day, task) -> task.status != TaskStatus.OVERDUE && !day.isBefore(today) }
        val limit = today.plusDays(WINDOW_DAYS)
        val days = rest.filter { (day, _) -> day.isBefore(limit) }
            .groupBy({ it.first }, { it.second })
            .toSortedMap()
            .map { (day, list) -> day to list }
        val later = rest.filter { (day, _) -> !day.isBefore(limit) }.sortedBy { it.first }.map { it.second }
        return Upcoming(overdue.sortedBy { dueDay(it.dueAt, zone) }, days, later)
    }
}
