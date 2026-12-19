package app.notesmcp.android.domain.format

import java.time.DateTimeException
import java.time.LocalDate
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.ZoneId

/**
 * The calendar day of a server due time, in the offset the server wrote it in (so a task due at 17:00 +05:30 is
 * due that day for the server's user, wherever the phone is). Null for a missing or unreadable value.
 */
fun dueDay(dueAt: String?, zone: ZoneId? = null): LocalDate? {
    if (dueAt.isNullOrBlank()) return null
    return try {
        val due = OffsetDateTime.parse(dueAt)
        // With a zone, the day is the one the instant falls on there, which is what the server's own lists use.
        if (zone == null) due.toLocalDate() else due.atZoneSameInstant(zone).toLocalDate()
    } catch (_: DateTimeException) {
        null
    }
}

/**
 * The time of day a task is due, where [dueDay] puts it; null at midnight, which is how a due date without a time
 * is stored, and for a missing or unreadable value.
 */
fun dueClock(dueAt: String?, zone: ZoneId? = null): LocalTime? {
    if (dueAt.isNullOrBlank()) return null
    return try {
        val due = OffsetDateTime.parse(dueAt)
        val time = if (zone == null) due.toLocalTime() else due.atZoneSameInstant(zone).toLocalTime()
        time.takeIf { it != LocalTime.MIDNIGHT }
    } catch (_: DateTimeException) {
        null
    }
}
