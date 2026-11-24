package app.notesmcp.android.domain.quickadd

import app.notesmcp.android.domain.model.Priority
import java.time.DateTimeException
import java.time.DayOfWeek
import java.time.LocalDate
import java.util.Locale

/** What the quick-add line means: the title and the tags, due day and priority recognised in it. */
data class QuickAdd(
    val title: String,
    val tags: List<String>,
    val due: LocalDate?,
    val priority: Priority?,
    /** The pieces recognised in the text, so the screen can highlight them and let the user undo one. */
    val recognised: List<Recognised>
)

/** One recognised word: [text] as typed, and what it was read as. */
data class Recognised(val text: String, val kind: Kind) {
    enum class Kind { TAG, DUE, PRIORITY }
}

private val WEEKDAYS = mapOf(
    "mon" to DayOfWeek.MONDAY, "monday" to DayOfWeek.MONDAY,
    "tue" to DayOfWeek.TUESDAY, "tues" to DayOfWeek.TUESDAY, "tuesday" to DayOfWeek.TUESDAY,
    "wed" to DayOfWeek.WEDNESDAY, "weds" to DayOfWeek.WEDNESDAY, "wednesday" to DayOfWeek.WEDNESDAY,
    "thu" to DayOfWeek.THURSDAY, "thur" to DayOfWeek.THURSDAY, "thurs" to DayOfWeek.THURSDAY,
    "thursday" to DayOfWeek.THURSDAY,
    "fri" to DayOfWeek.FRIDAY, "friday" to DayOfWeek.FRIDAY,
    "sat" to DayOfWeek.SATURDAY, "saturday" to DayOfWeek.SATURDAY,
    "sun" to DayOfWeek.SUNDAY, "sunday" to DayOfWeek.SUNDAY
)
private val PRIORITIES = mapOf(
    "urgent" to Priority.URGENT,
    "high" to Priority.HIGH,
    "medium" to Priority.MEDIUM,
    "med" to Priority.MEDIUM,
    "low" to Priority.LOW
)
private val ISO_DATE = Regex("^\\d{4}-\\d{2}-\\d{2}$")
private val TAG = Regex("^#([\\p{L}\\p{N}_-]+)$")
private const val DAYS_IN_WEEK = 7

/** A word starting with a backslash is kept as plain text, which is how a recognised word is undone. */
private const val ESCAPE = "\\"

/**
 * Reads a capture line such as "Call Sam fri #payments !high". Recognised words are taken out of the title:
 * #tags, !priority (urgent, high, medium or med, low), a due day (today, tomorrow, a weekday, an ISO date) and
 * "next week". Anything else stays in the title. The first date word and the first priority win; later ones stay
 * in the title. A word written with a leading backslash is always plain text.
 */
object QuickAddParser {
    fun parse(text: String, today: LocalDate): QuickAdd {
        val reader = Reader(today)
        val words = text.trim().split(Regex("\\s+")).filter { it.isNotEmpty() }
        var index = 0
        while (index < words.size) {
            index += reader.read(words[index], words.getOrNull(index + 1))
        }
        return reader.result()
    }
}

/** Takes the words one at a time and remembers what they meant. */
private class Reader(private val today: LocalDate) {
    private val kept = mutableListOf<String>()
    private val tags = mutableListOf<String>()
    private val recognised = mutableListOf<Recognised>()
    private var due: LocalDate? = null
    private var priority: Priority? = null

    /** Returns how many words were used: 2 for "next week", otherwise 1. */
    fun read(word: String, next: String?): Int {
        val lower = word.lowercase(Locale.ROOT)
        return when {
            word.startsWith(ESCAPE) -> {
                kept += word.removePrefix(ESCAPE)
                1
            }
            readTag(word) -> 1
            readPriority(word, lower) -> 1
            readNextWeek(word, lower, next) -> 2
            readDay(word, lower) -> 1
            else -> {
                kept += word
                1
            }
        }
    }

    fun result() = QuickAdd(kept.joinToString(" "), tags, due, priority, recognised)

    private fun readTag(word: String): Boolean {
        val tag = TAG.matchEntire(word)?.groupValues?.get(1) ?: return false
        if (tags.none { it.equals(tag, ignoreCase = true) }) tags += tag
        recognised += Recognised(word, Recognised.Kind.TAG)
        return true
    }

    private fun readPriority(word: String, lower: String): Boolean {
        val level = if (lower.startsWith("!")) PRIORITIES[lower.removePrefix("!")] else null
        if (level == null || priority != null) return false
        priority = level
        recognised += Recognised(word, Recognised.Kind.PRIORITY)
        return true
    }

    private fun readNextWeek(word: String, lower: String, next: String?): Boolean {
        if (due != null || lower != "next" || next?.lowercase(Locale.ROOT) != "week") return false
        due = today.with(DayOfWeek.MONDAY).plusDays(DAYS_IN_WEEK.toLong())
        recognised += Recognised("$word $next", Recognised.Kind.DUE)
        return true
    }

    private fun readDay(word: String, lower: String): Boolean {
        if (due != null) return false
        val day = dayOf(lower) ?: return false
        due = day
        recognised += Recognised(word, Recognised.Kind.DUE)
        return true
    }

    private fun dayOf(word: String): LocalDate? = when {
        word == "today" -> today
        word == "tomorrow" || word == "tmrw" -> today.plusDays(1)
        word in WEEKDAYS -> nextWeekday(WEEKDAYS.getValue(word))
        ISO_DATE.matches(word) -> parseIso(word)
        else -> null
    }

    /** A date like 2026-13-45 matches the shape but is not a day, so it stays in the title. */
    private fun parseIso(word: String): LocalDate? = try {
        LocalDate.parse(word)
    } catch (_: DateTimeException) {
        null
    }

    /** The next such weekday strictly after today, so "fri" on a Friday means next Friday. */
    private fun nextWeekday(target: DayOfWeek): LocalDate {
        val ahead = (target.value - today.dayOfWeek.value + DAYS_IN_WEEK) % DAYS_IN_WEEK
        return today.plusDays(if (ahead == 0) DAYS_IN_WEEK.toLong() else ahead.toLong())
    }
}
