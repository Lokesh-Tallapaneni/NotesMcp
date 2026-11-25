package app.notesmcp.android.domain.swipe

import app.notesmcp.android.core.settings.SwipeAction
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.edit.SnoozeChoice
import app.notesmcp.android.domain.edit.SnoozeChoices
import java.time.Instant
import java.time.ZoneId

/** The change to send for this swipe; null for NONE. "Tomorrow" is computed in the server's day. */
fun SwipeAction.toItemAction(now: Instant, zone: ZoneId): ItemAction? = when (this) {
    SwipeAction.NONE -> null
    SwipeAction.COMPLETE -> ItemAction.Complete()
    SwipeAction.SNOOZE_TOMORROW -> ItemAction.Snooze(SnoozeChoices.until(SnoozeChoice.TOMORROW, now, zone))
    SwipeAction.ARCHIVE -> ItemAction.Archive
}
