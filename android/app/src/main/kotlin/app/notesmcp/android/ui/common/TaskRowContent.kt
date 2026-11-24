package app.notesmcp.android.ui.common

import androidx.compose.runtime.Composable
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

private fun Priority.labelRes(): Int = when (this) {
    Priority.URGENT -> R.string.priority_urgent
    Priority.HIGH -> R.string.priority_high
    Priority.MEDIUM -> R.string.priority_medium
    Priority.LOW -> R.string.priority_low
}

/**
 * Builds the text a task row shows: project, overdue days or due day, waiting and holding counts, priority and
 * tags, joined by the row with " · ". The spoken description repeats the status in words (never colour alone).
 */
@Composable
fun TaskSummary.toRowContent(): RowContent {
    val locale = ConfigurationCompat.getLocales(LocalConfiguration.current)[0] ?: Locale.getDefault()
    val statusLabel = stringResource(status.labelRes())
    val parts = buildList {
        projectName?.let(::add)
        if (status == TaskStatus.OVERDUE && daysOverdue > 0) {
            add(pluralStringResource(R.plurals.row_overdue_days, daysOverdue, daysOverdue))
        } else {
            dueDay(dueAt, LocalServerZone.current)?.let {
                add(stringResource(R.string.row_due, DateTimeFormatter.ofPattern("MMM d", locale).format(it)))
            }
        }
        if (waitingOn > 0) add(stringResource(R.string.row_waits_on, waitingOn))
        if (holdsUp > 0) add(stringResource(R.string.row_holds_up, holdsUp))
        priority?.let { add(stringResource(it.labelRes())) }
        tags.forEach { add("#$it") }
        if (pending) add(stringResource(R.string.row_pending))
    }
    return RowContent(
        title = title,
        status = status.toItemStatus(),
        meta = parts,
        source = source,
        pending = pending,
        done = done,
        speakable = (listOf(title, statusLabel) + parts).joinToString(", ")
    )
}
