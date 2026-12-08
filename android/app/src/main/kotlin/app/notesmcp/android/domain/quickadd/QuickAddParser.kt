package app.notesmcp.android.domain.quickadd

import app.notesmcp.android.domain.model.Priority
import java.time.DayOfWeek
import java.time.LocalDate
import java.time.LocalTime
import java.util.Locale

/** What the quick-add line means: the title and the tags, due day and priority recognised in it. */
data class QuickAdd(
    val title: String,
    val tags: List<String>,
    val due: LocalDate?,
    val priority: Priority?,
    /** The pieces recognised in the text, so the screen can highlight them and let the user undo one. */
    val recognised: List<Recognised>,
    /** A time given with the date ("dec 4 !3pm"); null means the default due time. */
    val dueTime: LocalTime? = null,
    /** A repeat phrase as the server reads it ("every week", "every 2 days"); null when none was written. */
    val repeat: String? = null
)

/** One recognised word: [text] as typed, and what it was read as. */
data class Recognised(val text: String, val kind: Kind) {
    enum class Kind { TAG, DUE, PRIORITY, REPEAT }
}

private val PRIORITIES = mapOf(
    "urgent" to Priority.URGENT,
    "high" to Priority.HIGH,
    "medium" to Priority.MEDIUM,
    "med" to Priority.MEDIUM,
    "low" to Priority.LOW
)
private val TAG = Regex("^#([\\p{L}\\p{N}_-]+)$")
private const val DAYS_IN_WEEK = 7
private val REPEAT_UNITS = setOf("day", "week", "month", "year")

/** "every week", and "every other week" or "every 3 weeks". */
private const val SHORT_REPEAT = 2
private const val LONG_REPEAT = 3

private val REPEAT_UNITS_PLURAL = setOf("days", "weeks", "months", "years")

/** The counts the server repeats by (core/recurrence.py MAX_INTERVAL); another count is left in the title. */
private val REPEAT_COUNTS = 1..365

/** A word starting with a backslash is kept as plain text, which is how a recognised word is undone. */
private const val ESCAPE = "\\"

/**
 * Reads a capture line such as "Call Sam fri #payments !high". Recognised words are taken out of the title:
 * #tags, !priority (urgent, high, medium or med, low), a due day ([DatePhrases]: "fri", "next fri", "dec 4",
 * "4th of dec 2027", "in 3 days", ISO dates) with an optional time after it ("!3pm", or "3pm" when [timeWords]),
 * "next week", and a repeat (the web capture's phrases: "every day", "every weekday", "every other week",
 * "every 3 months"). Anything else stays in the title. The first date word and the first priority win; later ones stay
 * in the title. A word written with a leading backslash is always plain text.
 */
object QuickAddParser {
    fun parse(text: String, today: LocalDate, timeWords: Boolean = false): QuickAdd {
        val reader = Reader(today, timeWords)
        val words = text.trim().split(Regex("\\s+")).filter { it.isNotEmpty() }
        var index = 0
        while (index < words.size) {
            index += reader.read(words, index)
        }
        return reader.result()
    }
}

/** Takes the words one at a time and remembers what they meant. */
private class Reader(private val today: LocalDate, private val timeWords: Boolean) {
    private val kept = mutableListOf<String>()
    private val tags = mutableListOf<String>()
    private val recognised = mutableListOf<Recognised>()
    private var due: LocalDate? = null
    private var priority: Priority? = null
    private var dueTime: LocalTime? = null
    private var repeat: String? = null

    /** Returns how many words were used (a date phrase and its time can use several). */
    fun read(words: List<String>, index: Int): Int {
        val word = words[index]
        val next = words.getOrNull(index + 1)
        val lower = word.lowercase(Locale.ROOT)
        val date = if (due == null && !word.startsWith(ESCAPE)) DatePhrases.match(words, index, today) else null
        val repeatWords = if (repeat == null) repeatLength(words, index) else 0
        return when {
            word.startsWith(ESCAPE) -> {
                kept += word.removePrefix(ESCAPE)
                1
            }
            readTag(word) -> 1
            readPriority(word, lower) -> 1
            readNextWeek(word, lower, next) -> 2
            repeatWords > 0 -> readRepeat(words, index, repeatWords)
            date != null -> readDate(words, index, date)
            else -> {
                kept += word
                1
            }
        }
    }

    fun result() = QuickAdd(kept.joinToString(" "), tags, due, priority, recognised, dueTime, repeat)

    private fun readRepeat(words: List<String>, index: Int, length: Int): Int {
        val phrase = words.subList(index, index + length).joinToString(" ")
        repeat = phrase.lowercase(Locale.ROOT)
        recognised += Recognised(phrase, Recognised.Kind.REPEAT)
        return length
    }

    /** The phrase, and a time right after it: "!3pm" in capture, or "3pm" where [timeWords]. */
    private fun readDate(words: List<String>, index: Int, date: DateMatch): Int {
        due = date.day
        val after = words.getOrNull(index + date.words)
        val timeText = after?.let { if (it.startsWith("!")) it.removePrefix("!") else it.takeIf { timeWords } }
        dueTime = timeText?.let(DatePhrases::timeOf)
        val used = date.words + if (dueTime != null) 1 else 0
        recognised += Recognised(words.subList(index, index + used).joinToString(" "), Recognised.Kind.DUE)
        return used
    }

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
}

/** How many words from [index] form a repeat phrase, or 0: "every" then a unit, "other" and a unit, or a count. */
private fun repeatLength(words: List<String>, index: Int): Int {
    if (!words[index].equals("every", ignoreCase = true)) return 0
    val second = words.getOrNull(index + 1)?.lowercase(Locale.ROOT) ?: return 0
    val third = words.getOrNull(index + 2)?.lowercase(Locale.ROOT)
    return when {
        second in REPEAT_UNITS || second == "weekday" -> SHORT_REPEAT
        second == "other" && third in REPEAT_UNITS -> LONG_REPEAT
        second.toIntOrNull() in REPEAT_COUNTS && third in REPEAT_UNITS_PLURAL -> LONG_REPEAT
        else -> 0
    }
}
