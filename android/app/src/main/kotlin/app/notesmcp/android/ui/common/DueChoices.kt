package app.notesmcp.android.ui.common

import android.app.DatePickerDialog
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.ImeAction
import app.notesmcp.android.R
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.edit.PickDate
import app.notesmcp.android.domain.edit.PickedDue
import app.notesmcp.android.domain.edit.SnoozeChoice
import app.notesmcp.android.domain.edit.SnoozeChoices
import app.notesmcp.android.domain.model.Priority
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import java.time.Instant
import java.time.ZoneId

/**
 * The due date choices one item and a selection share: the coming days, a calendar, a typed date, and Clear when
 * [canClear]. For one item due at [dueAt] the calendar opens on that day and a picked day keeps its time of day
 * ([PickDate.keepTime]); otherwise the calendar opens on the server's today and a day starts at local midnight. A typed
 * time wins over both.
 */
@Composable
fun DueChoices(
    now: Instant,
    zone: ZoneId,
    canClear: Boolean,
    dueAt: String? = null,
    choose: (ItemAction) -> Unit
) {
    val keep = PickDate.keepTime(dueAt, zone)
    SheetTitle(stringResource(R.string.due_title))
    SnoozeChoice.entries.filter { it != SnoozeChoice.LATER_TODAY }.forEach { choice ->
        ChoiceButton(stringResource(choice.label())) {
            choose(ItemAction.SetDue(PickDate.dueAt(SnoozeChoices.day(choice, now, zone), zone, keep)))
        }
    }
    val context = LocalContext.current
    val start = PickDate.calendarStart(dueAt, zone, now.atZone(zone).toLocalDate())
    ChoiceButton(stringResource(R.string.due_calendar)) {
        DatePickerDialog(
            context,
            { _, year, month, day ->
                choose(ItemAction.SetDue(PickDate.dueAt(PickDate.calendarDay(year, month, day), zone, keep)))
            },
            start.year,
            start.monthValue - 1,
            start.dayOfMonth
        ).show()
    }
    PickADate(now, zone) { picked ->
        choose(ItemAction.SetDue(PickDate.dueAt(picked.day, zone, picked.time ?: keep)))
    }
    if (canClear) ChoiceButton(stringResource(R.string.due_clear)) { choose(ItemAction.ClearDue) }
}

/** A date typed in quick-add words ("fri", "tomorrow", "next week", "2026-12-04"), shown as the day it means. */
@Composable
private fun PickADate(now: Instant, zone: ZoneId, onPick: (PickedDue) -> Unit) {
    var text by rememberSaveable { mutableStateOf("") }
    val local = now.atZone(zone)
    val picked = PickDate.whenOf(text, local.toLocalDate(), local.toLocalTime())
    val day = picked?.day
    AppTextField(
        text,
        { text = it },
        label = stringResource(R.string.due_pick),
        placeholder = stringResource(R.string.due_pick_hint),
        error = if (text.isNotBlank() && day == null) stringResource(R.string.due_pick_unknown) else null,
        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
        keyboardActions = KeyboardActions(onDone = { picked?.let(onPick) })
    )
    if (picked != null && day != null) {
        AppButton(
            stringResource(R.string.due_pick_set, dayText(day, picked.time)),
            { onPick(picked) },
            Modifier.fillMaxWidth(),
            style = ButtonStyle.PRIMARY,
            fillWidth = true
        )
    }
}

/** The snooze times one item and a selection share; [choose] gets when the item wakes, as the server writes it. */
@Composable
fun SnoozeTimeChoices(now: Instant, zone: ZoneId, choose: (String) -> Unit) {
    SheetTitle(stringResource(R.string.snooze_title))
    SnoozeChoices.offered(now, zone).forEach { choice ->
        ChoiceButton(snoozeChoiceText(choice, now, zone)) { choose(SnoozeChoices.until(choice, now, zone)) }
    }
}

/**
 * The priority levels one item, a selection and quick add share, [current] marked; No priority when [canClear],
 * picked as null.
 */
@Composable
fun PriorityChoices(title: String, current: Priority?, canClear: Boolean, choose: (Priority?) -> Unit) {
    SheetTitle(title)
    Priority.entries.forEach { level ->
        ChoiceButton(stringResource(level.labelRes()), selected = level == current) { choose(level) }
    }
    if (canClear) ChoiceButton(stringResource(R.string.priority_none)) { choose(null) }
}
