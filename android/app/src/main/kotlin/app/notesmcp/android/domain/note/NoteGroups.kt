package app.notesmcp.android.domain.note

import app.notesmcp.android.domain.format.dueDay
import app.notesmcp.android.domain.model.NoteSummary
import java.time.LocalDate
import java.time.ZoneId
import java.time.temporal.ChronoUnit
import java.util.Locale

/** The recency groups of the Notes list (spec 9.4). */
enum class NoteGroup { PINNED, TODAY, THIS_WEEK, EARLIER }

private const val WEEK_DAYS = 7L

object NoteGroups {
    /** Non-empty groups in order. A note whose time cannot be read goes to Earlier rather than vanishing. */
    fun group(
        notes: List<NoteSummary>,
        today: LocalDate,
        zone: ZoneId? = null
    ): List<Pair<NoteGroup, List<NoteSummary>>> {
        val grouped = notes.groupBy { if (it.pinned) NoteGroup.PINNED else groupOf(it, today, zone) }
        return NoteGroup.entries.mapNotNull { group ->
            grouped[group]?.let {
                group to
                    if (group == NoteGroup.PINNED) it.sortedByDescending { n -> n.pinnedAt } else it
            }
        }
    }

    /** Every word must appear in the title or the first line of the body. */
    fun filter(notes: List<NoteSummary>, text: String): List<NoteSummary> {
        val tokens = text.trim().lowercase(Locale.ROOT).split(Regex("\\s+")).filter { it.isNotEmpty() }
        if (tokens.isEmpty()) return notes
        return notes.filter { note ->
            val haystack = "${note.title} ${note.preview}".lowercase(Locale.ROOT)
            tokens.all { it in haystack }
        }
    }

    /** The day a note changed is read in the server's [zone], the same zone [today] comes from. */
    private fun groupOf(note: NoteSummary, today: LocalDate, zone: ZoneId?): NoteGroup {
        val day = dueDay(note.updatedAt, zone) ?: return NoteGroup.EARLIER
        val age = ChronoUnit.DAYS.between(day, today)
        return when {
            age <= 0 -> NoteGroup.TODAY
            age < WEEK_DAYS -> NoteGroup.THIS_WEEK
            else -> NoteGroup.EARLIER
        }
    }
}
