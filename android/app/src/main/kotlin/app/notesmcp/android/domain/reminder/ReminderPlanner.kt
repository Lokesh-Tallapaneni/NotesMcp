package app.notesmcp.android.domain.reminder

import app.notesmcp.android.domain.model.TaskSummary
import java.time.DateTimeException
import java.time.Duration
import java.time.Instant
import java.time.OffsetDateTime

/** A task to announce: [key] is unique per task and due date, so a moved due date is announced again. */
data class Reminder(val key: String, val itemId: String, val title: String)

/** Chooses which due tasks to remind about now (spec 16, milestone 5). Pure: no clock, no storage. */
object ReminderPlanner {
    /** A task is announced this long before it is due... */
    val LEAD: Duration = Duration.ofMinutes(15)

    /** ...and for this long after, so a reminder missed while the phone was off is still shown, but not days later. */
    val MAX_AGE: Duration = Duration.ofHours(12)

    fun plan(tasks: List<TaskSummary>, now: Instant, alreadyShown: Set<String>): List<Reminder> = tasks
        .filter { !it.done && !it.pending && it.dueAt != null }
        .mapNotNull { task -> dueInstant(task.dueAt)?.let { due -> Triple(task, due, "${task.id}@${task.dueAt}") } }
        .filter { (_, due, key) -> isInWindow(due, now) && key !in alreadyShown }
        .sortedBy { (_, due, _) -> due }
        .map { (task, _, key) -> Reminder(key, task.id, task.title) }

    private fun isInWindow(due: Instant, now: Instant): Boolean =
        due <= now.plus(LEAD) && due >= now.minus(MAX_AGE)

    private fun dueInstant(text: String?): Instant? = try {
        text?.let { OffsetDateTime.parse(it).toInstant() }
    } catch (_: DateTimeException) {
        null
    }
}
