package app.notesmcp.android.domain.insights

import app.notesmcp.android.domain.model.DayCount
import java.time.LocalDate
import java.time.format.DateTimeParseException

/** The created-versus-done chart's days: always a run of calendar days, quiet days included as zero. */
object ChartDays {
    const val SPAN = 14

    /**
     * [span] consecutive days ending on the latest day in [days], each with its counts (zero when the server listed
     * nothing for it). Days that cannot be read as dates are dropped. Empty when nothing can be read.
     */
    fun fill(days: List<DayCount>, span: Int = SPAN): List<DayCount> {
        val byDay = days.mapNotNull { count -> dateOf(count.day)?.let { it to count } }.toMap()
        val end = byDay.keys.maxOrNull() ?: return emptyList()
        return (span - 1 downTo 0).map { back ->
            val day = end.minusDays(back.toLong())
            byDay[day]?.copy(day = day.toString()) ?: DayCount(day.toString(), 0, 0)
        }
    }

    private fun dateOf(text: String): LocalDate? = try {
        LocalDate.parse(text.take(ISO_DATE_LENGTH))
    } catch (_: DateTimeParseException) {
        null
    }

    private const val ISO_DATE_LENGTH = 10
}
