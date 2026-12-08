package app.notesmcp.android.domain.edit

import java.time.DayOfWeek
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.temporal.TemporalAdjusters

/** The quick snooze times offered on an item, the same as the web's `NM.snoozeChoices`. */
enum class SnoozeChoice { LATER_TODAY, TOMORROW, NEXT_WEEK }

object SnoozeChoices {
    /** "Later today" is 17:00; tomorrow and next Monday are 08:30, all in the server's day. */
    val LATER_TODAY_AT: LocalTime = LocalTime.of(17, 0)
    val MORNING_AT: LocalTime = LocalTime.of(8, 30)

    /** "Later today" is offered only while 17:00 is more than half an hour away, as on the web. */
    private val LATER_TODAY_MARGIN: Duration = Duration.ofMinutes(30)

    /** The choices to show at [now], in order. */
    fun offered(now: Instant, zone: ZoneId): List<SnoozeChoice> = SnoozeChoice.entries.filter {
        it != SnoozeChoice.LATER_TODAY || Duration.between(now, at(it, now, zone).toInstant()) > LATER_TODAY_MARGIN
    }

    /** The ISO text sent to the server for [choice]. */
    fun until(choice: SnoozeChoice, now: Instant, zone: ZoneId): String =
        at(choice, now, zone).toOffsetDateTime().toString()

    /** The time [choice] stands for, as shown beside it ("17:00", "Wed 08:30", "Mon 14 Dec"). */
    fun at(choice: SnoozeChoice, now: Instant, zone: ZoneId): ZonedDateTime {
        val day = day(choice, now, zone)
        return day.atTime(if (choice == SnoozeChoice.LATER_TODAY) LATER_TODAY_AT else MORNING_AT).atZone(zone)
    }

    /** The day [choice] falls on, for a due date without a time. */
    fun day(choice: SnoozeChoice, now: Instant, zone: ZoneId): LocalDate {
        val today = now.atZone(zone).toLocalDate()
        return when (choice) {
            SnoozeChoice.LATER_TODAY -> today
            SnoozeChoice.TOMORROW -> today.plusDays(1)
            SnoozeChoice.NEXT_WEEK -> today.with(TemporalAdjusters.next(DayOfWeek.MONDAY))
        }
    }
}
