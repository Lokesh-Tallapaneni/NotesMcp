package app.notesmcp.android.domain.swipe

import app.notesmcp.android.core.settings.SwipeAction
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.edit.PickDate
import app.notesmcp.android.domain.edit.SnoozeChoice
import app.notesmcp.android.domain.edit.SnoozeChoices
import java.time.Instant
import java.time.ZoneId

/**
 * The change to send for this swipe; null for NONE. "Tomorrow" is computed in the server's day; a task due at
 * [dueAt] keeps that time of day on its new day, and Undo puts the old due date back.
 */
fun SwipeAction.toItemAction(now: Instant, zone: ZoneId, dueAt: String? = null): ItemAction? = when (this) {
    SwipeAction.NONE -> null
    SwipeAction.COMPLETE -> ItemAction.Complete()
    SwipeAction.SNOOZE_TOMORROW -> ItemAction.Snooze(SnoozeChoices.until(SnoozeChoice.TOMORROW, now, zone))
    SwipeAction.DUE_TOMORROW -> ItemAction.SetDue(
        PickDate.dueAt(SnoozeChoices.day(SnoozeChoice.TOMORROW, now, zone), zone, PickDate.keepTime(dueAt, zone)),
        undo = dueAt?.let { ItemAction.SetDue(it) } ?: ItemAction.ClearDue
    )
    SwipeAction.ARCHIVE -> ItemAction.Archive
}
