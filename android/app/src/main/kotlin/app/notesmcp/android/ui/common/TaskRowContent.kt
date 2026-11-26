package app.notesmcp.android.ui.common

import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.core.os.ConfigurationCompat
import app.notesmcp.android.R
import app.notesmcp.android.domain.format.dueDay
import app.notesmcp.android.domain.model.Priority
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import java.time.format.DateTimeFormatter
import java.util.Locale

fun TaskStatus.toItemStatus(): ItemStatus = when (this) {
    TaskStatus.OPEN -> ItemStatus.OPEN
    TaskStatus.WAITING -> ItemStatus.WAITING
    TaskStatus.OVERDUE -> ItemStatus.OVERDUE
    TaskStatus.DONE -> ItemStatus.DONE
    TaskStatus.PLACEHOLDER -> ItemStatus.PLACEHOLDER
}

private fun TaskStatus.labelRes(): Int = when (this) {
    TaskStatus.OPEN -> R.string.status_open
    TaskStatus.WAITING -> R.string.status_waiting
    TaskStatus.OVERDUE -> R.string.status_overdue
    TaskStatus.DONE -> R.string.status_done
    TaskStatus.PLACEHOLDER -> R.string.status_placeholder
}

internal fun Priority.rowLabelRes(): Int = when (this) {
    Priority.URGENT -> R.string.priority_urgent
    Priority.HIGH -> R.string.priority_high
    Priority.MEDIUM -> R.string.priority_medium
    Priority.LOW -> R.string.priority_low
}

/** Tags a row shows before the rest collapse into "+n". */
const val ROW_MAX_TAGS = 2

/**
 * Builds the text a task row shows: overdue days or due day first (never cut), then project, waiting and holding
 * counts, priority and up to [maxTags] tags with "+n" for the rest, joined by the row with " · ". [showTags] false
 * drops tags (Today). The spoken description repeats the status in words (never colour alone).
 */
@Composable
fun TaskSummary.toRowContent(showTags: Boolean = true, maxTags: Int = ROW_MAX_TAGS): RowContent {
    val statusLabel = stringResource(status.labelRes())
    val due = dueText()
    val parts = buildList {
        projectName?.let(::add)
        // "@Sam", as on the web, so the person reads apart from tags ("#") and the project.
        assignee?.let { add("@$it") }
        if (waitingOn > 0) add(stringResource(R.string.row_waits_on, waitingOn))
        if (holdsUp > 0) add(stringResource(R.string.row_holds_up, holdsUp))
        priority?.let { add(stringResource(it.rowLabelRes())) }
        if (showTags) {
            visibleTags(tags, maxTags).forEach { add("#$it") }
            if (tags.size > maxTags) add(stringResource(R.string.row_more_tags, tags.size - maxTags))
        }
        if (pending) add(stringResource(R.string.row_pending))
    }
    return RowContent(
        title = title,
        status = status.toItemStatus(),
        meta = parts,
        due = due,
        source = source,
        pending = pending,
        done = done,
        speakable = (listOf(title, statusLabel) + listOfNotNull(due) + parts).joinToString(", ")
    )
}

/** The first [max] tags; the rest are counted, not listed. */
fun visibleTags(tags: List<String>, max: Int): List<String> = tags.take(max.coerceAtLeast(0))

@Composable
private fun TaskSummary.dueText(): String? {
    if (status == TaskStatus.OVERDUE && daysOverdue > 0) {
        return pluralStringResource(R.plurals.row_overdue_days, daysOverdue, daysOverdue)
    }
    val day = dueDay(dueAt, LocalServerZone.current) ?: return null
    return stringResource(R.string.row_due, rowDayFormatter().format(day))
}

/** One formatter per locale for every row: parsing the pattern per row cost measurable time when a list filled. */
@Composable
private fun rowDayFormatter(): DateTimeFormatter {
    val configuration = LocalConfiguration.current
    return remember(configuration) {
        val locale = ConfigurationCompat.getLocales(configuration)[0] ?: Locale.getDefault()
        DateTimeFormatter.ofPattern("MMM d", locale)
    }
}
