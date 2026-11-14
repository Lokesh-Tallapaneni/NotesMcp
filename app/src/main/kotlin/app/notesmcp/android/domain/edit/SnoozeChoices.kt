package app.notesmcp.android.domain.edit

import java.time.DayOfWeek
import java.time.Instant
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.temporal.ChronoUnit
import java.time.temporal.TemporalAdjusters

private const val MORNING_HOUR = 9
private const val LATER_HOURS = 3L

/** The quick snooze times offered on an item, computed in the server's day so "tomorrow" matches Today. */
enum class SnoozeChoice { LATER_TODAY, TOMORROW, WEEKEND, NEXT_WEEK }

object SnoozeChoices {
    /** The ISO text sent to the server for [choice], always strictly after [now]. */
    fun until(choice: SnoozeChoice, now: Instant, zone: ZoneId): String {
        val local = now.atZone(zone)
        val at = when (choice) {
            SnoozeChoice.LATER_TODAY -> local.truncatedTo(ChronoUnit.HOURS).plusHours(LATER_HOURS)
            SnoozeChoice.TOMORROW -> morning(local.plusDays(1))
            SnoozeChoice.WEEKEND -> morning(local.with(TemporalAdjusters.next(DayOfWeek.SATURDAY)))
            SnoozeChoice.NEXT_WEEK -> morning(local.with(TemporalAdjusters.next(DayOfWeek.MONDAY)))
        }
        return at.toOffsetDateTime().toString()
    }

    private fun morning(day: ZonedDateTime): ZonedDateTime =
        day.truncatedTo(ChronoUnit.DAYS).withHour(MORNING_HOUR)
}
