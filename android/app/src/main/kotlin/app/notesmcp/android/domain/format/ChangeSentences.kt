package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.DiffLine
import app.notesmcp.android.domain.model.Priority
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeParseException

/** One thing a change did, as the UI says it: never a field name or a raw timestamp. */
sealed interface ChangeSentence {
    data object Created : ChangeSentence

    data object Edited : ChangeSentence

    data object EditedNote : ChangeSentence

    data class Renamed(val title: String) : ChangeSentence

    /** A body edit that only flipped one checkbox: the line's text and whether it is now ticked. */
    data class Ticked(val text: String, val checked: Boolean) : ChangeSentence

    data object MarkedDone : ChangeSentence

    data object Reopened : ChangeSentence

    /**
     * [day] is in the server's zone; null when the change did not say which day. [from] is the day before the change,
     * when it can be read; [first] when there was no due date before.
     */
    data class DueChanged(val day: LocalDate?, val from: LocalDate? = null, val first: Boolean = false) : ChangeSentence

    /** [was] is the day that was removed, when the change said it. */
    data class DueRemoved(val was: LocalDate? = null) : ChangeSentence

    data class Snoozed(val day: LocalDate?) : ChangeSentence

    data object Woken : ChangeSentence

    data class PriorityChanged(val level: Priority?, val from: Priority? = null) : ChangeSentence

    data class PriorityRemoved(val was: Priority? = null) : ChangeSentence

    data class Tagged(val names: List<String>) : ChangeSentence

    data class Untagged(val names: List<String>) : ChangeSentence

    data object MovedToProject : ChangeSentence

    data object RemovedFromProject : ChangeSentence

    data object MovedUnder : ChangeSentence

    data object NoLongerUnder : ChangeSentence

    /** A parent change with no diff to say which way it went (same words as the web). */
    data object ParentChanged : ChangeSentence

    data object Archived : ChangeSentence

    data object Restored : ChangeSentence

    /** Deleted in the tool it syncs with. */
    data object Deleted : ChangeSentence

    data object MadeTask : ChangeSentence

    data object MadeNote : ChangeSentence

    data object AssigneeChanged : ChangeSentence

    data object WaitsOnAdded : ChangeSentence

    data object WaitsOnRemoved : ChangeSentence

    data object Linked : ChangeSentence

    data object Unlinked : ChangeSentence

    data object Commented : ChangeSentence

    data object Pinned : ChangeSentence

    data object Unpinned : ChangeSentence

    /** [repeats] null: the change is known only by its operation, so whether it now repeats is not known. */
    data class RepeatChanged(val repeats: Boolean?) : ChangeSentence

    /** [day] null with [removed] false: planned, but the day is not known (operation only). */
    data class PlanChanged(val day: LocalDate?, val evening: Boolean, val removed: Boolean) : ChangeSentence
}

/** Turns a change (its operation and field diff) into sentences. One formatter for Inbox, Activity and history. */
object ChangeSentences {
    private const val CREATED_MARKER = "__created__"
    private const val TRUE = "true"

    /** The sentences for a change; a field the app does not know reads as "Edited", once. */
    fun of(op: String, diff: List<DiffLine>, zone: ZoneId): List<ChangeSentence> {
        if (diff.isEmpty()) return listOf(ofOp(op))
        if (diff.any { it.field == CREATED_MARKER }) return listOf(ChangeSentence.Created)
        return diff.flatMap { fieldSentences(it, zone) }.distinct().ifEmpty { listOf(ofOp(op)) }
    }

    /**
     * Whether the changed item is a task, read from what the change did: only a task can be done, dated, snoozed,
     * prioritised, assigned or wait on another. Null when the change says nothing either way.
     */
    fun isTask(op: String, diff: List<DiffLine>): Boolean? {
        val said = of(op, diff, ZoneOffset.UTC)
        return when {
            said.any { it == ChangeSentence.MadeNote } -> false
            said.any(::isTaskOnly) -> true
            else -> null
        }
    }

    /** A change known only by its operation (item history, Today's recent list). */
    fun ofOp(op: String): ChangeSentence = OPS[op] ?: ChangeSentence.Edited

    private fun fieldSentences(line: DiffLine, zone: ZoneId): List<ChangeSentence> = when (line.field) {
        "title" -> listOf(ChangeSentence.Renamed(Markdown.plainTitle(line.to.orEmpty())))
        "body" -> listOf(tickedLine(line.from, line.to) ?: ChangeSentence.EditedNote)
        "done" -> listOf(if (line.to == TRUE) ChangeSentence.MarkedDone else ChangeSentence.Reopened)
        "archived" -> listOf(if (line.to == TRUE) ChangeSentence.Archived else ChangeSentence.Restored)
        "is_task" -> listOf(if (line.to == TRUE) ChangeSentence.MadeTask else ChangeSentence.MadeNote)
        "due_at", "due" ->
            listOf(dueSentence(line, zone))
        "snoozed_until" -> listOf(line.to?.let { ChangeSentence.Snoozed(dayOf(it, zone)) } ?: ChangeSentence.Woken)
        "priority" -> listOf(
            line.to?.let { ChangeSentence.PriorityChanged(Priority.parse(it), Priority.parse(line.from)) }
                ?: ChangeSentence.PriorityRemoved(Priority.parse(line.from))
        )
        "tags" -> tagSentences(line)
        "project_id" ->
            listOf(if (line.to == null) ChangeSentence.RemovedFromProject else ChangeSentence.MovedToProject)
        "parent_id" -> listOf(if (line.to == null) ChangeSentence.NoLongerUnder else ChangeSentence.MovedUnder)
        "assignee" -> listOf(ChangeSentence.AssigneeChanged)
        "repeat" -> listOf(ChangeSentence.RepeatChanged(repeats = line.to != null))
        "plan" -> listOf(planSentence(line.to))
        "done_at" -> emptyList()
        else -> listOf(ChangeSentence.Edited)
    }

    private fun dueSentence(line: DiffLine, zone: ZoneId): ChangeSentence {
        val before = line.from?.let { dayOf(it, zone) }
        val after = line.to ?: return ChangeSentence.DueRemoved(before)
        return ChangeSentence.DueChanged(dayOf(after, zone), before, first = line.from == null)
    }

    /** A plan is stored as `{"day": "2026-12-08", "evening": false}`; its JSON text arrives here. */
    private fun planSentence(text: String?): ChangeSentence {
        if (text == null) return ChangeSentence.PlanChanged(day = null, evening = false, removed = true)
        val day = PLAN_DAY.find(text)?.groupValues?.get(1)?.let { runCatching { LocalDate.parse(it) }.getOrNull() }
        return ChangeSentence.PlanChanged(day, evening = PLAN_EVENING.containsMatchIn(text), removed = false)
    }

    private val PLAN_DAY = Regex("\"day\"\\s*:\\s*\"([0-9-]+)\"")
    private val PLAN_EVENING = Regex("\"evening\"\\s*:\\s*true")

    private fun tagSentences(line: DiffLine): List<ChangeSentence> {
        val before = namesOf(line.from)
        val after = namesOf(line.to)
        val added = after - before.toSet()
        val removed = before - after.toSet()
        return buildList {
            if (added.isNotEmpty()) add(ChangeSentence.Tagged(added))
            if (removed.isNotEmpty()) add(ChangeSentence.Untagged(removed))
        }
    }

    private fun namesOf(text: String?): List<String> =
        text.orEmpty().split(DiffLine.LIST_SEPARATOR).map { it.trim() }.filter { it.isNotEmpty() }

    /** The day a timestamp falls on in the server's zone; a plain date is taken as it is; anything else is null. */
    private fun dayOf(text: String, zone: ZoneId): LocalDate? = try {
        OffsetDateTime.parse(text).atZoneSameInstant(zone).toLocalDate()
    } catch (_: DateTimeParseException) {
        try {
            LocalDate.parse(text)
        } catch (_: DateTimeParseException) {
            null
        }
    }

    private fun isTaskOnly(sentence: ChangeSentence): Boolean = when (sentence) {
        ChangeSentence.MarkedDone,
        ChangeSentence.Reopened,
        ChangeSentence.Woken,
        ChangeSentence.MadeTask,
        ChangeSentence.AssigneeChanged,
        ChangeSentence.WaitsOnAdded,
        ChangeSentence.WaitsOnRemoved,
        is ChangeSentence.DueChanged,
        is ChangeSentence.DueRemoved,
        is ChangeSentence.Snoozed,
        is ChangeSentence.PriorityChanged,
        is ChangeSentence.PriorityRemoved,
        is ChangeSentence.RepeatChanged,
        is ChangeSentence.PlanChanged -> true
        else -> false
    }

    private val OPS: Map<String, ChangeSentence> = mapOf(
        "add_item" to ChangeSentence.Created,
        "sync_create" to ChangeSentence.Created,
        "sync_update" to ChangeSentence.Edited,
        "sync_complete" to ChangeSentence.MarkedDone,
        "sync_reopen" to ChangeSentence.Reopened,
        "sync_delete" to ChangeSentence.Deleted,
        "created" to ChangeSentence.Created,
        "update_item" to ChangeSentence.Edited,
        "edited" to ChangeSentence.Edited,
        "set_body" to ChangeSentence.EditedNote,
        "mark_done" to ChangeSentence.MarkedDone,
        "completed" to ChangeSentence.MarkedDone,
        "mark_undone" to ChangeSentence.Reopened,
        "archive_item" to ChangeSentence.Archived,
        "archived" to ChangeSentence.Archived,
        "restore_item" to ChangeSentence.Restored,
        "unarchive_item" to ChangeSentence.Restored,
        "snooze" to ChangeSentence.Snoozed(null),
        "unsnooze" to ChangeSentence.Woken,
        "set_due" to ChangeSentence.DueChanged(null),
        "set_priority" to ChangeSentence.PriorityChanged(null),
        "set_project" to ChangeSentence.MovedToProject,
        "set_parent" to ChangeSentence.ParentChanged,
        "add_tags" to ChangeSentence.Tagged(emptyList()),
        "remove_tags" to ChangeSentence.Untagged(emptyList()),
        "set_assignee" to ChangeSentence.AssigneeChanged,
        "add_dependency" to ChangeSentence.WaitsOnAdded,
        "remove_dependency" to ChangeSentence.WaitsOnRemoved,
        "link_items" to ChangeSentence.Linked,
        "unlink_items" to ChangeSentence.Unlinked,
        "add_comment" to ChangeSentence.Commented,
        "pin_item" to ChangeSentence.Pinned,
        "unpin_item" to ChangeSentence.Unpinned,
        "set_repeat" to ChangeSentence.RepeatChanged(null),
        "set_remote_repeat" to ChangeSentence.RepeatChanged(null),
        "set_plan" to ChangeSentence.PlanChanged(day = null, evening = false, removed = false)
    )

    private val TASK_LINE = Regex("""^((?:\s*>)*\s*(?:[-*+]|\d+[.)])\s+\[)([ xX])\](.*)$""")

    /** The one checkbox a body edit flipped, when that is all it changed (same rule as the web's NM.diff). */
    private fun tickedLine(before: String?, after: String?): ChangeSentence.Ticked? {
        val old = before?.split("\n").orEmpty()
        val new = after?.split("\n")?.takeIf { before != null && it.size == old.size }.orEmpty()
        val changed = new.indices.singleOrNull { old[it] != new[it] } ?: return null
        val was = TASK_LINE.find(old[changed])?.destructured
        val (start, mark, text) = TASK_LINE.find(new[changed])?.destructured ?: return null
        return ChangeSentence.Ticked(Markdown.plainTitle(text.trim()), mark != " ")
            .takeIf { was != null && was.component1() == start && was.component3() == text }
    }
}
