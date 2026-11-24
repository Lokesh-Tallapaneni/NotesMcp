package app.notesmcp.android.domain.task

import app.notesmcp.android.domain.format.dueDay
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import java.time.LocalDate
import java.time.ZoneId
import java.time.temporal.ChronoUnit

private const val WEEK_DAYS = 7L
private val STATUS_ORDER = listOf(TaskStatus.OVERDUE, TaskStatus.OPEN, TaskStatus.WAITING)

/** The date buckets of "Group by due". */
enum class DueBucket { OVERDUE, TODAY, THIS_WEEK, LATER, NO_DATE }

/** What a section of the Tasks list stands for; the screen turns it into words. */
sealed interface SectionKey {
    data object Everything : SectionKey

    /** [name] is null for tasks with no project. */
    data class Project(val name: String?) : SectionKey

    data class Status(val status: TaskStatus, val done: Boolean) : SectionKey

    data class Due(val bucket: DueBucket) : SectionKey
}

data class TaskSection(val key: SectionKey, val rows: List<TaskSummary>)

object TaskSections {
    /** Splits [rows] (already filtered and ordered) into sections, keeping each section in the given order. */
    fun of(rows: List<TaskSummary>, group: TaskGroup, today: LocalDate, zone: ZoneId? = null): List<TaskSection> =
        when (group) {
            TaskGroup.NONE -> listOf(TaskSection(SectionKey.Everything, rows))
            TaskGroup.PROJECT -> rows.groupBy { it.projectName }
                .map { (name, inGroup) -> TaskSection(SectionKey.Project(name), inGroup) }
                .sortedWith(compareBy(nullsLast()) { (it.key as SectionKey.Project).name?.lowercase() })
            TaskGroup.STATUS -> rows.groupBy { SectionKey.Status(it.status, it.done) }
                .map { (key, inGroup) -> TaskSection(key, inGroup) }
                .sortedBy { statusRank(it.key as SectionKey.Status) }
            TaskGroup.DUE -> rows.groupBy { bucketOf(it, today, zone) }
                .map { (bucket, inGroup) -> TaskSection(SectionKey.Due(bucket), inGroup) }
                .sortedBy { (it.key as SectionKey.Due).bucket.ordinal }
        }

    /** Overdue first, then open, then waiting, and done tasks last. */
    private fun statusRank(key: SectionKey.Status): Int = when {
        key.done -> STATUS_ORDER.size
        else -> STATUS_ORDER.indexOf(key.status)
    }

    private fun bucketOf(task: TaskSummary, today: LocalDate, zone: ZoneId?): DueBucket {
        val day = dueDay(task.dueAt, zone) ?: return DueBucket.NO_DATE
        val ahead = ChronoUnit.DAYS.between(today, day)
        return when {
            ahead < 0 -> DueBucket.OVERDUE
            ahead == 0L -> DueBucket.TODAY
            ahead < WEEK_DAYS -> DueBucket.THIS_WEEK
            else -> DueBucket.LATER
        }
    }
}
