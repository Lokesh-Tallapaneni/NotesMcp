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
    val repeat: String? = null,
    /** The project named by "project:Home" or 'project:"Garden plans"', when it names one; null otherwise. */
    val projectWord: String? = null
)

/** One recognised word: [text] as typed, and what it was read as. */
data class Recognised(val text: String, val kind: Kind) {
    enum class Kind { TAG, DUE, PRIORITY, REPEAT, PROJECT }
}

private val PRIORITIES = mapOf(
    "urgent" to Priority.URGENT,
    "high" to Priority.HIGH,
    "medium" to Priority.MEDIUM,
    "med" to Priority.MEDIUM,
    "low" to Priority.LOW
)

/** p1 to p4, as in Todoist: p1 is the most urgent. */
private val P_LEVELS = mapOf(
    "p1" to Priority.URGENT,
    "p2" to Priority.HIGH,
    "p3" to Priority.MEDIUM,
    "p4" to Priority.LOW
)
private const val PROJECT_PREFIX = "project:"
private const val QUOTE = "\""
private val HALF_DAY = setOf("am", "pm")

/** A time with am or pm ("4pm", "9:30am") is read anywhere; a 24-hour one ("16:00") only right after a day. */
private val AMPM = Regex("^(1[0-2]|0?[1-9])(?::[0-5]\\d)?(am|pm)$")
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
 * Reads a capture line such as "Call Sam fri 4pm #payments p1", the same words as the web's quick add. Recognised
 * words are taken out of the title: #tags; a priority (!urgent, !high, !medium or !med, !low, or p1 to p4); a due
 * day ([DatePhrases]: "fri", "next fri", "dec 4", "4th of dec 2027", "in 3 days", ISO dates) with an optional time
 * after it ("4pm", "at 16:30", "!3pm"); a time on its own ("at 4pm", today, or tomorrow once [now] has passed it);
 * "next week"; a repeat ("every day", "every weekday", "every other week", "every 3 months"); and "project:Home"
 * when [findProject] knows the name. Anything else stays in the title. The first of each wins; later ones stay in
 * the title. A word written with a leading backslash is always plain text.
 */
object QuickAddParser {
    fun parse(
        text: String,
        today: LocalDate,
        now: LocalTime? = null,
        findProject: ((String) -> Boolean)? = null
    ): QuickAdd {
        val reader = Reader(today, now, findProject)
        val words = text.trim().split(Regex("\\s+")).filter { it.isNotEmpty() }
        var index = 0
        while (index < words.size) {
            index += reader.read(words, index)
        }
        return reader.result()
    }
}

/** Takes the words one at a time and remembers what they meant. */
private class Reader(
    private val today: LocalDate,
    private val now: LocalTime?,
    private val findProject: ((String) -> Boolean)?
) {
    private val kept = mutableListOf<String>()
    private val tags = mutableListOf<String>()
    private val recognised = mutableListOf<Recognised>()
    private var due: LocalDate? = null
    private var priority: Priority? = null
    private var dueTime: LocalTime? = null
    private var repeat: String? = null
    private var projectWord: String? = null

    /** The day was only implied by a time on its own ("4pm fri": fri still sets the day). */
    private var dayFromTime = false

    /** Returns how many words were used (a date phrase and its time can use several). */
    fun read(words: List<String>, index: Int): Int =
        readWord(words[index]) ?: readPhrase(words, index) ?: keep(words[index])

    private fun keep(word: String): Int {
        kept += word
        return 1
    }

    /** One word that means something by itself: an escaped word, a #tag, a priority. */
    private fun readWord(word: String): Int? = when {
        word.startsWith(ESCAPE) -> keep(word.removePrefix(ESCAPE))
        readTag(word) -> 1
        readPriority(word, word.lowercase(Locale.ROOT)) -> 1
        else -> null
    }

    /** Words that can run over several: a project, a repeat, then a day and its time. */
    private fun readPhrase(words: List<String>, index: Int): Int? {
        val projectWords = if (projectWord == null) projectLength(words, index) else 0
        val repeatWords = if (repeat == null) repeatLength(words, index) else 0
        return when {
            projectWords > 0 -> readProject(words, index, projectWords)
            repeatWords > 0 -> readRepeat(words, index, repeatWords)
            else -> readWhen(words, index)
        }
    }

    /** "next week", a day ("fri", "dec 4") with its time, or a time on its own ("at 4pm"). */
    private fun readWhen(words: List<String>, index: Int): Int? {
        val word = words[index]
        val open = due == null || dayFromTime
        val date = if (open) DatePhrases.match(words, index, today) else null
        val timeWords = if (dueTime == null) timeLength(words, index) else 0
        return when {
            open && readNextWeek(word, word.lowercase(Locale.ROOT), words.getOrNull(index + 1)) -> 2
            date != null -> readDate(words, index, date)
            timeWords > 0 -> readTimeAlone(words, index, timeWords)
            else -> null
        }
    }

    fun result() = QuickAdd(kept.joinToString(" "), tags, due, priority, recognised, dueTime, repeat, projectWord)

    /** 'project:Home', or 'project:"Garden plans"' over several words, when [findProject] knows the name. */
    private fun projectLength(words: List<String>, index: Int): Int {
        val first = words[index]
        if (findProject == null || !first.lowercase(Locale.ROOT).startsWith(PROJECT_PREFIX)) return 0
        val rest = first.substring(PROJECT_PREFIX.length)
        val length = if (rest.startsWith(QUOTE)) {
            val end = (index until words.size).firstOrNull { i ->
                val w = if (i == index) rest.removePrefix(QUOTE) else words[i]
                w.endsWith(QUOTE)
            } ?: return 0
            end - index + 1
        } else {
            1
        }
        val name = nameOf(words, index, length)
        return if (name.isNotEmpty() && findProject.invoke(name)) length else 0
    }

    private fun nameOf(words: List<String>, index: Int, length: Int): String =
        words.subList(index, index + length).joinToString(" ").substring(PROJECT_PREFIX.length).removeSurrounding(QUOTE)

    private fun readProject(words: List<String>, index: Int, length: Int): Int {
        projectWord = nameOf(words, index, length)
        recognised += Recognised(words.subList(index, index + length).joinToString(" "), Recognised.Kind.PROJECT)
        return length
    }

    /** "4pm", "at 9:30 am" or "!14:00" with no day: today, or tomorrow once [now] is past it. */
    private fun readTimeAlone(words: List<String>, index: Int, length: Int): Int {
        val used = words.subList(index, index + length)
        val at = if (words[index].equals("at", ignoreCase = true)) 1 else 0
        val time = timeAt(words, index + at) ?: return 0
        dueTime = time
        if (due == null) {
            due = if (now != null && !time.isAfter(now)) today.plusDays(1) else today
            dayFromTime = true
        }
        recognised += Recognised(used.joinToString(" "), Recognised.Kind.DUE)
        return length
    }

    private fun readRepeat(words: List<String>, index: Int, length: Int): Int {
        val phrase = words.subList(index, index + length).joinToString(" ")
        repeat = phrase.lowercase(Locale.ROOT)
        recognised += Recognised(phrase, Recognised.Kind.REPEAT)
        return length
    }

    /** The phrase, and a time right after it ("4pm", "at 16:30", "!3pm", "9:30 am"). */
    private fun readDate(words: List<String>, index: Int, date: DateMatch): Int {
        due = date.day
        dayFromTime = false
        val start = index + date.words
        val at = if (words.getOrNull(start).equals("at", ignoreCase = true)) 1 else 0
        val time = if (dueTime == null) timeAt(words, start + at) else null
        val used = date.words + if (time != null) at + timeSpan(words.subList(start + at, words.size)) else 0
        if (time != null) dueTime = time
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
        val level = if (lower.startsWith("!")) PRIORITIES[lower.removePrefix("!")] else P_LEVELS[lower]
        if (level == null || priority != null) return false
        priority = level
        recognised += Recognised(word, Recognised.Kind.PRIORITY)
        return true
    }

    private fun readNextWeek(word: String, lower: String, next: String?): Boolean {
        if (lower != "next" || next?.lowercase(Locale.ROOT) != "week") return false
        due = today.with(DayOfWeek.MONDAY).plusDays(DAYS_IN_WEEK.toLong())
        dayFromTime = false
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

/** The time written at [index]: "4pm", "16:00", "!3pm", or two words "9:30 am"; null when there is none. */
private fun timeAt(words: List<String>, index: Int): LocalTime? {
    val word = words.getOrNull(index)?.removePrefix("!") ?: return null
    val half = words.getOrNull(index + 1)?.lowercase(Locale.ROOT)
    return if (half in HALF_DAY) clockTime(word + half) else clockTime(word)
}

/** A time of day; with am or pm the hour is 1 to 12, so "13pm" is not a time. */
private fun clockTime(text: String): LocalTime? {
    val lower = text.lowercase(Locale.ROOT)
    return if (lower.endsWith("am") || lower.endsWith("pm")) {
        lower.takeIf(AMPM::matches)?.let(DatePhrases::timeOf)
    } else {
        DatePhrases.timeOf(lower)
    }
}

/** How many words the time at the start of [words] takes: two for "9:30 am", one otherwise. */
private fun timeSpan(words: List<String>): Int =
    if (words.getOrNull(1)?.lowercase(Locale.ROOT) in HALF_DAY && clockTime(words[0] + words[1]) != null) 2 else 1

/**
 * How many words from [index] are a time that stands without a day: "!14:00" (any time), "4pm" or "at 9:30 am"
 * (a time with am or pm, after an optional "at"); 0 when there is none. "John 3:16" and "4 apples" stay text.
 */
private fun timeLength(words: List<String>, index: Int): Int {
    val word = words[index]
    if (word.startsWith("!")) return if (clockTime(word.removePrefix("!")) != null) 1 else 0
    val at = if (word.equals("at", ignoreCase = true)) 1 else 0
    val first = words.getOrNull(index + at)?.lowercase(Locale.ROOT) ?: return 0
    val half = words.getOrNull(index + at + 1)?.lowercase(Locale.ROOT)
    return when {
        AMPM.matches(first) -> at + 1
        half in HALF_DAY && AMPM.matches(first + half) -> at + 2
        else -> 0
    }
}
