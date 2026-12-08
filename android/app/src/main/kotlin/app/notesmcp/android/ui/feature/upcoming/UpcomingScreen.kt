package app.notesmcp.android.ui.feature.upcoming

import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.res.stringResource
import androidx.core.os.ConfigurationCompat
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.task.Upcoming
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.toRowContent
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale

/** Open tasks with a due date: overdue first, then each coming day, then later. */
@Composable
fun UpcomingRoute(viewModel: ResourceViewModel<Upcoming>, onOpen: (String) -> Unit, modifier: Modifier = Modifier) {
    val locale = ConfigurationCompat.getLocales(LocalConfiguration.current)[0] ?: Locale.getDefault()
    val dayFormat = DateTimeFormatter.ofPattern("EEEE, d MMMM", locale)
    val overdueLabel = stringResource(R.string.tasks_tab_overdue)
    val laterLabel = stringResource(R.string.upcoming_later)
    ResourceRoute(viewModel, stringResource(R.string.upcoming_title), modifier) { upcoming ->
        upcomingRows(upcoming, overdueLabel, laterLabel, dayFormat::format, onOpen)
    }
}

internal fun LazyListScope.upcomingRows(
    upcoming: Upcoming,
    overdueLabel: String,
    laterLabel: String,
    dayLabel: (LocalDate) -> String,
    onOpen: (String) -> Unit
) {
    if (upcoming.isEmpty) item(key = "empty") { MutedText(stringResource(R.string.upcoming_empty)) }
    group("overdue", overdueLabel, upcoming.overdue, onOpen, more = upcoming.overdueMore)
    upcoming.days.forEach { (day, tasks) -> group("day-$day", dayLabel(day), tasks, onOpen) }
    group("later", laterLabel, upcoming.later, onOpen)
}

private fun LazyListScope.group(
    key: String,
    title: String,
    tasks: List<TaskSummary>,
    onOpen: (String) -> Unit,
    more: Boolean = false
) {
    if (tasks.isEmpty()) return
    // "500+" when the server holds more than were read, as on the web.
    val count = if (more) "${tasks.size}+" else tasks.size.toString()
    item(key = "$key-title", contentType = "section") { SectionHeader(title, count = count) }
    items(tasks.size, key = { "$key:${tasks[it].id}" }, contentType = { "task" }) { index ->
        val task = tasks[index]
        ListRow(task.toRowContent(), { onOpen(task.id) }, Modifier.padding(horizontal = Spacing.md))
    }
}
