package app.notesmcp.android.ui.common

import android.content.res.Resources
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.core.os.ConfigurationCompat
import app.notesmcp.android.R
import app.notesmcp.android.domain.format.dueClock
import app.notesmcp.android.domain.format.dueDay
import app.notesmcp.android.domain.model.Priority
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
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

internal fun Priority.labelRes(): Int = when (this) {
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
 * drops tags (Today); [showDue] false drops a due day the list heading already names (Upcoming's day groups), but
 * the spoken description still says it; [showProject] false drops the project on that project's own page. The
 * spoken description repeats the status in words (never colour alone).
 */
@Composable
fun TaskSummary.toRowContent(
    showTags: Boolean = true,
    maxTags: Int = ROW_MAX_TAGS,
    showDue: Boolean = true,
    showProject: Boolean = true
): RowContent = rowContent(rowWords(), showTags, maxTags, showDue, showProject)

/** What turns a task into row text outside composition: strings, the server's zone and the day format. */
class RowWords(
    val resources: Resources,
    val zone: ZoneId?,
    val dayFormat: DateTimeFormatter,
    /** The day "Today" means, in the server's zone. */
    val today: LocalDate = LocalDate.now(zone ?: ZoneId.systemDefault())
)

/** The same row text as [toRowContent], built without composition (the Tasks list measures rows ahead of time). */
fun TaskSummary.rowContent(
    words: RowWords,
    showTags: Boolean = true,
    maxTags: Int = ROW_MAX_TAGS,
    showDue: Boolean = true,
    showProject: Boolean = true
): RowContent {
    val res = words.resources
    val statusLabel = res.getString(status.labelRes())
    val due = dueText(words)
    val parts = buildList {
        projectName?.takeIf { showProject }?.let(::add)
        // "@Sam", as on the web, so the person reads apart from tags ("#") and the project.
        assignee?.let { add("@$it") }
        if (waitingOn > 0) add(res.getString(R.string.row_waits_on, waitingOn))
        if (holdsUp > 0) add(res.getString(R.string.row_holds_up, holdsUp))
        priority?.let { add(res.getString(it.labelRes())) }
        if (showTags) {
            visibleTags(tags, maxTags).forEach { add("#$it") }
            if (tags.size > maxTags) add(res.getString(R.string.row_more_tags, tags.size - maxTags))
        }
        if (pending) add(res.getString(R.string.row_pending))
    }
    return RowContent(
        title = title,
        status = status.toItemStatus(),
        meta = parts,
        due = due.takeIf { showDue },
        source = source,
        ref = ref,
        pending = pending,
        done = done,
        speakable = (listOf(title, statusLabel) + listOfNotNull(due) + parts + listOfNotNull(ref)).joinToString(", ")
    )
}

/** The first [max] tags; the rest are counted, not listed. */
fun visibleTags(tags: List<String>, max: Int): List<String> = tags.take(max.coerceAtLeast(0))

private fun TaskSummary.dueText(words: RowWords): String? =
    dueWords(if (status == TaskStatus.OVERDUE) daysOverdue else 0, dueAt, words)

/**
 * "5 days overdue" when late, else "Due Today", "Due Tomorrow" or "Due Fri 18 Dec", as the web's NM.day says it;
 * null without a due date.
 */
fun dueWords(daysOverdue: Int, dueAt: String?, words: RowWords): String? {
    val res = words.resources
    if (daysOverdue > 0) return res.getQuantityString(R.plurals.row_overdue_days, daysOverdue, daysOverdue)
    val day = dueDay(dueAt, words.zone) ?: return null
    return res.getString(R.string.row_due, dayWords(day, words))
}

/** "Today", "Tomorrow", "Yesterday" or "Fri 18 Dec" for [day], as the web's NM.day says it. */
fun dayWords(day: LocalDate, words: RowWords): String {
    val res = words.resources
    return when (day) {
        words.today -> res.getString(R.string.row_day_today)
        words.today.plusDays(1) -> res.getString(R.string.row_day_tomorrow)
        words.today.minusDays(1) -> res.getString(R.string.row_day_yesterday)
        else -> words.dayFormat.format(day)
    }
}

/**
 * When a task is due, for its details: "Today" or "Fri 18 Dec" as rows and the web say it, with the time only when
 * one was set ("Today, 4:00 PM"); a date without a time is stored as midnight and never reads "12:00 AM".
 */
@Composable
fun dueDetail(dueAt: String): String {
    val words = rowWords()
    val day = dueDay(dueAt, words.zone) ?: return dateTime(dueAt)
    val clock = dueClock(dueAt, words.zone) ?: return dayWords(day, words)
    val time = DateTimeFormatter.ofLocalizedTime(FormatStyle.SHORT).withLocale(currentLocale())
    return "${dayWords(day, words)}, ${time.format(clock)}"
}

/** The same [RowWords] as a task row uses, for other rows that say when something is due. */
@Composable
fun rowWords(): RowWords {
    val zone = LocalServerZone.current
    val today = LocalRowToday.current
        ?: LocalAppClock.current.now().atZone(zone ?: ZoneId.systemDefault()).toLocalDate()
    return RowWords(LocalContext.current.resources, zone, rowDayFormatter(), today)
}

/** One formatter per locale for every row: parsing the pattern per row cost measurable time when a list filled. */
@Composable
fun rowDayFormatter(): DateTimeFormatter {
    val configuration = LocalConfiguration.current
    return remember(configuration) {
        val locale = ConfigurationCompat.getLocales(configuration)[0] ?: Locale.getDefault()
        DateTimeFormatter.ofPattern("EEE d MMM", locale)
    }
}
