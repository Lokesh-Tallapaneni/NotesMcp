package app.notesmcp.android.ui.common

import androidx.annotation.StringRes
import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.edit.SnoozeChoice
import app.notesmcp.android.domain.edit.SnoozeChoices
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

/** A snooze choice with its time, as the web's menu shows it: "Later today · 17:00", "Tomorrow · Sun 08:30". */
@Composable
fun snoozeChoiceText(choice: SnoozeChoice, now: Instant, zone: ZoneId): String {
    val pattern = when (choice) {
        SnoozeChoice.LATER_TODAY -> "HH:mm"
        SnoozeChoice.TOMORROW -> "EEE HH:mm"
        SnoozeChoice.NEXT_WEEK -> "EEE d MMM"
    }
    val detail = DateTimeFormatter.ofPattern(pattern, currentLocale()).format(SnoozeChoices.at(choice, now, zone))
    return stringResource(R.string.snooze_choice, stringResource(choice.label()), detail)
}

/** The choice's name alone, for a due date ("Tomorrow", "Next week"). */
@StringRes
fun SnoozeChoice.label(): Int = when (this) {
    SnoozeChoice.LATER_TODAY -> R.string.snooze_later_today
    SnoozeChoice.TOMORROW -> R.string.snooze_tomorrow
    SnoozeChoice.NEXT_WEEK -> R.string.snooze_next_week
}
