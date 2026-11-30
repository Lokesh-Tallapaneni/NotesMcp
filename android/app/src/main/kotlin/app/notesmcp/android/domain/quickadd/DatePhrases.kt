package app.notesmcp.android.domain.quickadd

import java.time.DateTimeException
import java.time.DayOfWeek
import java.time.LocalDate
import java.time.LocalTime
import java.util.Locale

/** A date phrase found at a word: the day it means and how many words it used. */
data class DateMatch(val day: LocalDate, val words: Int)

internal val WEEKDAYS = mapOf(
    "mon" to DayOfWeek.MONDAY, "monday" to DayOfWeek.MONDAY,
    "tue" to DayOfWeek.TUESDAY, "tues" to DayOfWeek.TUESDAY, "tuesday" to DayOfWeek.TUESDAY,
    "wed" to DayOfWeek.WEDNESDAY, "weds" to DayOfWeek.WEDNESDAY, "wednesday" to DayOfWeek.WEDNESDAY,
    "thu" to DayOfWeek.THURSDAY, "thur" to DayOfWeek.THURSDAY, "thurs" to DayOfWeek.THURSDAY,
    "thursday" to DayOfWeek.THURSDAY,
    "fri" to DayOfWeek.FRIDAY, "friday" to DayOfWeek.FRIDAY,
    "sat" to DayOfWeek.SATURDAY, "saturday" to DayOfWeek.SATURDAY,
    "sun" to DayOfWeek.SUNDAY, "sunday" to DayOfWeek.SUNDAY
)

private val MONTHS: Map<String, Int> = buildMap {
    listOf(
        "january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
        "november", "december"
    ).forEachIndexed { index, name ->
        put(name, index + 1)
        put(name.take(SHORT_MONTH), index + 1)
    }
    put("sept", SEPTEMBER)
}
private const val SHORT_MONTH = 3
private const val SEPTEMBER = 9

/** The words after the first that a phrase may use ("4th of dec 2027" uses three). */
private const val LOOKAHEAD = 3
private const val DAYS_IN_WEEK = 7
private val DAY = Regex("^(\\d{1,2})(st|nd|rd|th)?$")
private val YEAR = Regex("^\\d{4}$")
private val ISO_DATE = Regex("^\\d{4}-\\d{2}-\\d{2}$")
private val COUNT = Regex("^\\d{1,3}$")
private val TIME = Regex("^(\\d{1,2})(?::(\\d{2}))?(am|pm)?$")
private const val NOON = 12
private const val LAST_HOUR = 23

/**
 * The date phrases people type, the same table as the web (round 4 contract, section 4): today, tomorrow,
 * weekdays ("fri", "this thu", "next fri"; never today), month and day in either order with an optional
 * ordinal, "of" and year ("dec 4", "4th of dec", "december 4th, 2027"), "in N days|weeks" and ISO dates. A day
 * without a year is the next such day, today included. Numeric forms like "5/1" are not dates.
 */
object DatePhrases {
    /** The phrase starting at [words][start], or null. Words are compared lower-case with trailing commas dropped. */
    fun match(words: List<String>, start: Int, today: LocalDate): DateMatch? {
        val read = (0..LOOKAHEAD).map { words.getOrNull(start + it)?.lowercase(Locale.ROOT)?.trimEnd(',') }
        val first = read[0] ?: return null
        val rest = read.drop(1)
        return single(first, today)?.let { DateMatch(it, 1) }
            ?: weekdayAfter(first, rest, today)
            ?: inCount(first, rest, today)
            ?: monthFirst(first, rest, today)
            ?: dayFirst(first, rest, today)
    }

    /** "3pm", "15:00", "9:30am" as a time of day, or null. */
    fun timeOf(word: String): LocalTime? {
        val match = TIME.matchEntire(word.lowercase(Locale.ROOT)) ?: return null
        val (hourText, minuteText, half) = match.destructured
        if (half.isEmpty() && minuteText.isEmpty()) return null
        var hour = hourText.toInt()
        if (half == "pm" && hour < NOON) hour += NOON
        if (half == "am" && hour == NOON) hour = 0
        val minute = minuteText.ifEmpty { "0" }.toInt()
        return if (hour <= LAST_HOUR && minute < MINUTES) LocalTime.of(hour, minute) else null
    }

    private const val MINUTES = 60

    private fun single(word: String, today: LocalDate): LocalDate? = when {
        word == "today" -> today
        word == "tomorrow" || word == "tmrw" -> today.plusDays(1)
        word in WEEKDAYS -> nextWeekday(WEEKDAYS.getValue(word), today)
        ISO_DATE.matches(word) -> dateOrNull { LocalDate.parse(word) }
        else -> null
    }

    private fun weekdayAfter(first: String, rest: List<String?>, today: LocalDate): DateMatch? {
        if (first != "this" && first != "next") return null
        val day = WEEKDAYS[rest[0] ?: return null] ?: return null
        return DateMatch(nextWeekday(day, today), 1 + 1)
    }

    /** "in 3 days", "in 2 weeks". */
    private fun inCount(first: String, rest: List<String?>, today: LocalDate): DateMatch? {
        val count = rest[0]?.takeIf { first == "in" && COUNT.matches(it) }?.toLong() ?: return null
        val day = when (rest[1]) {
            "day", "days" -> today.plusDays(count)
            "week", "weeks" -> today.plusWeeks(count)
            else -> return null
        }
        return DateMatch(day, 1 + rest.take(2).size)
    }

    /** "dec 4", "december 4th, 2027". */
    private fun monthFirst(first: String, rest: List<String?>, today: LocalDate): DateMatch? {
        val month = MONTHS[first] ?: return null
        val day = rest[0]?.let(::dayNumber) ?: return null
        val year = rest[1]?.takeIf { YEAR.matches(it) }?.toInt()
        val date = dated(year, month, day, today) ?: return null
        return DateMatch(date, 1 + 1 + (if (year != null) 1 else 0))
    }

    /** "4 dec", "4th of dec", "4 dec 2027". */
    private fun dayFirst(first: String, rest: List<String?>, today: LocalDate): DateMatch? {
        val day = dayNumber(first) ?: return null
        val after = if (rest[0] == "of") rest.drop(1) else rest
        val month = after[0]?.let { MONTHS[it] } ?: return null
        val year = after[1]?.takeIf { YEAR.matches(it) }?.toInt()
        val used = 1 + (rest.size - after.size) + 1 + (if (year != null) 1 else 0)
        return dated(year, month, day, today)?.let { DateMatch(it, used) }
    }

    private fun dayNumber(word: String): Int? = DAY.matchEntire(word)?.groupValues?.get(1)?.toInt()

    /** With no year, the next such day, today included; an impossible day (feb 30) is no date. */
    private fun dated(year: Int?, month: Int, day: Int, today: LocalDate): LocalDate? {
        if (year != null) return dateOrNull { LocalDate.of(year, month, day) }
        val thisYear = dateOrNull { LocalDate.of(today.year, month, day) }
        return if (thisYear != null && !thisYear.isBefore(today)) {
            thisYear
        } else {
            dateOrNull { LocalDate.of(today.year + 1, month, day) }
        }
    }

    private fun dateOrNull(make: () -> LocalDate): LocalDate? = try {
        make()
    } catch (_: DateTimeException) {
        null
    }

    /** The next such weekday strictly after today, so "thu" on a Thursday means next Thursday. */
    private fun nextWeekday(target: DayOfWeek, today: LocalDate): LocalDate {
        val ahead = (target.value - today.dayOfWeek.value + DAYS_IN_WEEK) % DAYS_IN_WEEK
        return today.plusDays(if (ahead == 0) DAYS_IN_WEEK.toLong() else ahead.toLong())
    }
}
