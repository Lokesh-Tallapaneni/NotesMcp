package app.notesmcp.android.domain.reminder

import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.edit.SnoozeChoice
import app.notesmcp.android.domain.edit.SnoozeChoices
import java.time.Instant
import java.time.ZoneId

/** The two buttons on a reminder notification. */
enum class ReminderAction(val wire: String) {
    COMPLETE("complete"),
    SNOOZE("snooze");

    /** Complete finishes the task; Snooze hides it until later today (the next hour boundary plus a while). */
    fun toItemAction(now: Instant, zone: ZoneId): ItemAction = when (this) {
        COMPLETE -> ItemAction.Complete()
        SNOOZE -> ItemAction.Snooze(SnoozeChoices.until(SnoozeChoice.LATER_TODAY, now, zone))
    }

    companion object {
        /** The action named in a broadcast; null for anything else, so a stray intent does nothing. */
        fun parse(wire: String?): ReminderAction? = entries.firstOrNull { it.wire == wire }
    }
}
