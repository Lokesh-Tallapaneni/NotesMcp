package app.notesmcp.android.domain.edit

import app.notesmcp.android.domain.quickadd.QuickAddParser
import java.time.LocalDate
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter

/** A day picked in words, with the time given after it ("dec 4 3pm"); null time means the default. */
data class PickedDue(val day: LocalDate, val time: LocalTime?)

/** "Pick a date" on the Due sheet: the same date words as quick add ("fri", "dec 4", "next week", 2026-12-04). */
object PickDate {
    /** A day picked without a time, for an item with none yet, is due at its local midnight (as on the web). */
    val DEFAULT_DUE_TIME: LocalTime = LocalTime.MIDNIGHT

    /** The day [text] names, or null when it is not only a date (anything left over means it was not understood). */
    fun dayOf(text: String, today: LocalDate, now: LocalTime): LocalDate? = whenOf(text, today, now)?.day

    /**
     * The day and (in a date field, as words: "dec 4 3pm") time [text] names, or null when it is not only that. A time
     * alone is today, or tomorrow once [now] is past it, as in quick add.
     */
    fun whenOf(text: String, today: LocalDate, now: LocalTime): PickedDue? {
        val parsed = QuickAddParser.parse(text, today, now = now)
        val day = parsed.due ?: return null
        return PickedDue(day, parsed.dueTime).takeIf {
            parsed.title.isBlank() && parsed.tags.isEmpty() && parsed.priority == null
        }
    }

    /**
     * The time of day an item due at [dueAt] keeps when it moves to another day: its time on the server's clock
     * ([zone]), or null when it has no due yet (then the default). The web's NM.dueOnDay follows the same rule.
     */
    fun keepTime(dueAt: String?, zone: ZoneId): LocalTime? = dueAt?.let {
        OffsetDateTime.parse(it).atZoneSameInstant(zone).toLocalTime().withSecond(0).withNano(0)
    }

    /** The day the calendar opens on: an item's due day on the server's clock ([zone]), else [today]. */
    fun calendarStart(dueAt: String?, zone: ZoneId, today: LocalDate): LocalDate =
        dueAt?.let { OffsetDateTime.parse(it).atZoneSameInstant(zone).toLocalDate() } ?: today

    /** The day a platform calendar answers: its month counts from 0 (java.util.Calendar). */
    fun calendarDay(year: Int, zeroBasedMonth: Int, dayOfMonth: Int): LocalDate =
        LocalDate.of(year, zeroBasedMonth + 1, dayOfMonth)

    /** The due time the server is sent for [day] in [zone] (at [time], else the default), with its offset. */
    fun dueAt(day: LocalDate, zone: ZoneId, time: LocalTime? = null): String = DateTimeFormatter.ISO_OFFSET_DATE_TIME
        .format(ZonedDateTime.of(day, time ?: DEFAULT_DUE_TIME, zone).toOffsetDateTime())
}
