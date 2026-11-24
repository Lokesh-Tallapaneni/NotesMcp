package app.notesmcp.android.domain.time

import java.time.DateTimeException
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZoneOffset

/**
 * The calendar day on the server (spec 12.5): "today" follows the server's time zone, or UTC when an older server
 * does not say. A zone name the phone does not know is treated as UTC rather than crashing.
 */
object ServerDay {
    fun today(now: Instant, timezone: String?): LocalDate = now.atZone(zoneOf(timezone)).toLocalDate()

    /** The server's zone, or UTC when it did not report one or the name is unknown. */
    fun zoneOf(timezone: String?): ZoneId {
        if (timezone.isNullOrBlank()) return ZoneOffset.UTC
        return try {
            ZoneId.of(timezone)
        } catch (_: DateTimeException) {
            ZoneOffset.UTC
        }
    }
}
