package app.notesmcp.android.domain.edit

import app.notesmcp.android.domain.quickadd.QuickAddParser
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter

/** "Pick a date" on the Due sheet: the same date words as quick add ("fri", "tomorrow", "next week", 2026-12-04). */
object PickDate {
    /** A day typed without a time is due late afternoon, as quick add does. */
    val DEFAULT_DUE_TIME: LocalTime = LocalTime.of(17, 0)

    /** The day [text] names, or null when it is not only a date (anything left over means it was not understood). */
    fun dayOf(text: String, today: LocalDate): LocalDate? {
        val parsed = QuickAddParser.parse(text, today)
        return parsed.due?.takeIf { parsed.title.isBlank() && parsed.tags.isEmpty() && parsed.priority == null }
    }

    /** The due time the server is sent for [day] in [zone], with its offset. */
    fun dueAt(day: LocalDate, zone: ZoneId): String =
        DateTimeFormatter.ISO_OFFSET_DATE_TIME.format(ZonedDateTime.of(day, DEFAULT_DUE_TIME, zone).toOffsetDateTime())
}
