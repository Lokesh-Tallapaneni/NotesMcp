package app.notesmcp.android.ui.feature.upcoming

import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.res.stringResource
import androidx.core.os.ConfigurationCompat
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.task.Upcoming
import app.notesmcp.android.ui.common.LocalQuickAdd
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.tokens.rowMotion
import app.notesmcp.android.ui.feature.tasks.RowSelection
import app.notesmcp.android.ui.feature.tasks.SelectableTaskRow
import app.notesmcp.android.ui.feature.tasks.TaskSelecting
import app.notesmcp.android.ui.feature.tasks.WithTaskSelection
import app.notesmcp.android.ui.feature.tasks.headerFrame
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale

/** Open tasks with a due date: overdue first, then each coming day, then later. Rows select and swipe as on Tasks. */
@Composable
fun UpcomingRoute(
    viewModel: ResourceViewModel<Upcoming>,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier,
    selecting: TaskSelecting? = null
) {
    val locale = ConfigurationCompat.getLocales(LocalConfiguration.current)[0] ?: Locale.getDefault()
    val dayFormat = DateTimeFormatter.ofPattern("EEEE, d MMMM", locale)
    val overdueLabel = stringResource(R.string.tasks_tab_overdue)
    val laterLabel = stringResource(R.string.upcoming_later)
    WithTaskSelection(selecting, viewModel, Upcoming::allTasks, modifier) { selection ->
        ResourceRoute(viewModel, stringResource(R.string.upcoming_title), headerFrame = selection.headerFrame()) {
            upcomingRows(it, overdueLabel, laterLabel, dayFormat::format, onOpen, selection)
        }
    }
}

internal fun LazyListScope.upcomingRows(
    upcoming: Upcoming,
    overdueLabel: String,
    laterLabel: String,
    dayLabel: (LocalDate) -> String,
    onOpen: (String) -> Unit,
    selection: RowSelection? = null
) {
    if (upcoming.isEmpty) {
        item(key = "empty") {
            EmptyState(
                title = stringResource(R.string.upcoming_empty),
                body = stringResource(R.string.upcoming_empty_body),
                actionLabel = stringResource(R.string.empty_add_task),
                onAction = LocalQuickAdd.current?.let { add -> { add.open(asTask = true) } }
            )
        }
    }
    group("overdue", overdueLabel, upcoming.overdue, onOpen, selection, more = upcoming.overdueMore)
    // A day's heading already says the day, so its rows leave it out (overdue and later rows each differ).
    upcoming.days.forEach { (day, tasks) ->
        group("day-$day", dayLabel(day), tasks, onOpen, selection, showDue = false)
    }
    group("later", laterLabel, upcoming.later, onOpen, selection)
}

private fun LazyListScope.group(
    key: String,
    title: String,
    tasks: List<TaskSummary>,
    onOpen: (String) -> Unit,
    selection: RowSelection?,
    more: Boolean = false,
    showDue: Boolean = true
) {
    if (tasks.isEmpty()) return
    // "500+" when the server holds more than were read, as on the web.
    val count = if (more) "${tasks.size}+" else tasks.size.toString()
    item(key = "$key-title", contentType = "section") { SectionHeader(title, count = count) }
    items(tasks.size, key = { "$key:${tasks[it].id}" }, contentType = { "task" }) { index ->
        val task = tasks[index]
        SelectableTaskRow(task, selection, onOpen, rowMotion(), showDue = showDue)
    }
}
