package app.notesmcp.android.ui.common

import androidx.compose.runtime.Composable
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.res.stringResource
import androidx.core.os.ConfigurationCompat
import app.notesmcp.android.R
import app.notesmcp.android.domain.format.ChangeSentence
import app.notesmcp.android.domain.format.ChangeSentences
import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.domain.model.DiffLine
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

private const val DAY_PATTERN = "EEE d MMM"

/** The sentences for a change, in the server's zone: "Due changed to Fri 27 Nov", "Marked done". */
@Composable
fun changeSentences(entry: ChangeEntry): List<String> {
    val zone = LocalServerZone.current ?: ZoneId.systemDefault()
    return ChangeSentences.of(entry.op, entry.diff, zone).map { it.text() }
}

/** What a history row did, said from its diff when it has one ("Priority set to Low"), as the web's history does. */
@Composable
fun historyText(op: String, diff: List<DiffLine>): String {
    val zone = LocalServerZone.current ?: ZoneId.systemDefault()
    return ChangeSentences.of(op, diff, zone).map { it.text() }.joinToString(" · ")
}

/** What an operation did, for history rows that carry no field diff. */
@Composable
fun opLabel(op: String): String = ChangeSentences.ofOp(op).text()

@Composable
fun ChangeSentence.text(): String = when (this) {
    ChangeSentence.Created -> stringResource(R.string.change_created)
    ChangeSentence.Edited -> stringResource(R.string.change_edited)
    ChangeSentence.EditedNote -> stringResource(R.string.change_edited_note)
    is ChangeSentence.Renamed -> stringResource(R.string.change_renamed, title)
    is ChangeSentence.Ticked -> stringResource(if (checked) R.string.change_ticked else R.string.change_unticked, text)
    ChangeSentence.MarkedDone -> stringResource(R.string.change_marked_done)
    ChangeSentence.Reopened -> stringResource(R.string.change_reopened)
    is ChangeSentence.DueChanged ->
        if (from != null && from != day) said(from, day) { dayText(it) } else said(day) { dayText(it) }
    is ChangeSentence.DueRemoved -> said(was) { dayText(it) }
    is ChangeSentence.Snoozed ->
        day?.let { stringResource(R.string.change_snoozed_until, dayText(it)) }
            ?: stringResource(R.string.change_snoozed)
    ChangeSentence.Woken -> stringResource(R.string.change_woken)
    is ChangeSentence.PriorityChanged ->
        said(from, level) { stringResource(it.labelRes()) }
    is ChangeSentence.PriorityRemoved -> said(was) { stringResource(it.labelRes()) }
    is ChangeSentence.Tagged ->
        if (names.isEmpty()) {
            stringResource(R.string.change_tagged)
        } else {
            stringResource(R.string.change_tagged_with, tags(names))
        }
    is ChangeSentence.Untagged ->
        if (names.isEmpty()) {
            stringResource(R.string.change_untagged)
        } else {
            stringResource(R.string.change_untagged_with, tags(names))
        }
    is ChangeSentence.RepeatChanged -> stringResource(repeatRes(repeats))
    is ChangeSentence.PlanChanged -> planText(this)
    else -> stringResource(plainRes())
}

/** [valueRes] filled with the value before and the one after, or the only one known, as [name] says them. */
@Composable
private fun <T : Any> ChangeSentence.said(first: T?, second: T? = null, name: @Composable (T) -> String): String {
    val known = listOfNotNull(first, second).map { name(it) }
    return stringResource(valueRes(), known.firstOrNull().orEmpty(), known.getOrNull(1).orEmpty())
}

/** The words of a due or priority change: they name what was there before when it is known and differs. */
internal fun ChangeSentence.valueRes(): Int = when (this) {
    is ChangeSentence.DueChanged -> when {
        day == null -> R.string.change_due_changed
        first -> R.string.change_due_set
        from != null && from != day -> R.string.change_due_changed_from_to
        // Only the time moved, or the old date could not be read.
        else -> R.string.change_due_changed_to
    }
    is ChangeSentence.DueRemoved -> if (was == null) R.string.change_due_removed else R.string.change_due_removed_was
    is ChangeSentence.PriorityChanged -> when {
        level == null -> R.string.change_priority_changed
        from == null -> R.string.change_priority_set
        else -> R.string.change_priority_changed_from_to
    }
    is ChangeSentence.PriorityRemoved ->
        if (was == null) R.string.change_priority_removed else R.string.change_priority_removed_was
    else -> plainRes()
}

private fun repeatRes(repeats: Boolean?): Int = when (repeats) {
    true -> R.string.change_repeat_set
    false -> R.string.change_repeat_removed
    null -> R.string.change_repeat_changed
}

@Composable
private fun planText(plan: ChangeSentence.PlanChanged): String {
    val day = plan.day
    return when {
        plan.removed -> stringResource(R.string.change_plan_removed)
        day == null -> stringResource(R.string.change_plan_changed)
        plan.evening -> stringResource(R.string.change_planned_for_evening, dayText(day))
        else -> stringResource(R.string.change_planned_for, dayText(day))
    }
}

private fun ChangeSentence.plainRes(): Int = when (this) {
    ChangeSentence.MovedToProject -> R.string.change_moved_to_project
    ChangeSentence.RemovedFromProject -> R.string.change_removed_from_project
    ChangeSentence.MovedUnder -> R.string.change_moved_under
    ChangeSentence.NoLongerUnder -> R.string.change_no_longer_under
    ChangeSentence.ParentChanged -> R.string.change_parent_changed
    ChangeSentence.Archived -> R.string.change_archived
    ChangeSentence.Restored -> R.string.change_restored
    ChangeSentence.Deleted -> R.string.change_deleted
    ChangeSentence.MadeTask -> R.string.change_made_task
    ChangeSentence.MadeNote -> R.string.change_made_note
    ChangeSentence.AssigneeChanged -> R.string.change_assignee
    ChangeSentence.WaitsOnAdded -> R.string.change_waits_on_added
    ChangeSentence.WaitsOnRemoved -> R.string.change_waits_on_removed
    ChangeSentence.Linked -> R.string.change_linked
    ChangeSentence.Unlinked -> R.string.change_unlinked
    ChangeSentence.Commented -> R.string.change_commented
    ChangeSentence.Pinned -> R.string.change_pinned
    ChangeSentence.Unpinned -> R.string.change_unpinned
    else -> R.string.change_edited
}

/** The line for a run of the same change on many items ("6 items created"): the wording differs from the single one. */
internal fun ChangeSentence.groupRes(): Int = when (this) {
    ChangeSentence.Created -> R.string.change_group_created
    ChangeSentence.Edited, ChangeSentence.EditedNote, is ChangeSentence.Renamed, is ChangeSentence.Ticked ->
        R.string.change_group_edited
    ChangeSentence.MarkedDone -> R.string.change_group_marked_done
    ChangeSentence.Reopened -> R.string.change_group_reopened
    is ChangeSentence.DueChanged -> R.string.change_group_due_changed
    is ChangeSentence.DueRemoved -> R.string.change_group_due_removed
    is ChangeSentence.Snoozed -> R.string.change_group_snoozed
    ChangeSentence.Woken -> R.string.change_group_woken
    is ChangeSentence.PriorityChanged -> R.string.change_group_priority_changed
    is ChangeSentence.PriorityRemoved -> R.string.change_group_priority_removed
    is ChangeSentence.Tagged -> R.string.change_group_tagged
    is ChangeSentence.Untagged -> R.string.change_group_untagged
    ChangeSentence.MovedToProject -> R.string.change_group_moved_to_project
    ChangeSentence.RemovedFromProject -> R.string.change_group_removed_from_project
    ChangeSentence.MovedUnder -> R.string.change_group_moved_under
    ChangeSentence.NoLongerUnder -> R.string.change_group_no_longer_under
    ChangeSentence.ParentChanged -> R.string.change_group_parent_changed
    ChangeSentence.Archived -> R.string.change_group_archived
    ChangeSentence.Restored -> R.string.change_group_restored
    ChangeSentence.Deleted -> R.string.change_group_deleted
    ChangeSentence.MadeTask -> R.string.change_group_made_task
    ChangeSentence.MadeNote -> R.string.change_group_made_note
    ChangeSentence.AssigneeChanged -> R.string.change_group_assignee
    ChangeSentence.WaitsOnAdded -> R.string.change_group_waits_on_added
    ChangeSentence.WaitsOnRemoved -> R.string.change_group_waits_on_removed
    ChangeSentence.Linked -> R.string.change_group_linked
    ChangeSentence.Unlinked -> R.string.change_group_unlinked
    ChangeSentence.Commented -> R.string.change_group_commented
    ChangeSentence.Pinned -> R.string.change_group_pinned
    ChangeSentence.Unpinned -> R.string.change_group_unpinned
    is ChangeSentence.RepeatChanged -> R.string.change_group_repeat
    is ChangeSentence.PlanChanged -> R.string.change_group_plan
}

private fun tags(names: List<String>): String = names.joinToString(" ") { "#$it" }

/** "Fri 27 Nov, 4:00 PM" in the reader's language; just the day when [time] is null. */
@Composable
fun dayText(day: LocalDate, time: LocalTime?): String {
    val format = clockFormat()
    val clock = time?.let { format.format(it) }
    return listOfNotNull(dayText(day), clock).joinToString(", ")
}

/** "Fri 27 Nov" in the reader's language. */
@Composable
fun dayText(day: LocalDate): String {
    val locale = ConfigurationCompat.getLocales(LocalConfiguration.current)[0] ?: Locale.getDefault()
    return DateTimeFormatter.ofPattern(DAY_PATTERN, locale).format(day)
}
