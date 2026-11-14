package app.notesmcp.android.domain.format

import java.time.DateTimeException
import java.time.LocalDate
import java.time.OffsetDateTime

/**
 * The calendar day of a server due time, in the offset the server wrote it in (so a task due at 17:00 +05:30 is
 * due that day for the server's user, wherever the phone is). Null for a missing or unreadable value.
 */
fun dueDay(dueAt: String?): LocalDate? {
    if (dueAt.isNullOrBlank()) return null
    return try {
        OffsetDateTime.parse(dueAt).toLocalDate()
    } catch (_: DateTimeException) {
        null
    }
}
