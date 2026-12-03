package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.ChangeEntry
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeParseException

/** One line of a change list: a single change, or a run of the same plain change that reads as "6 items created". */
sealed interface ChangeLine {
    val first: ChangeEntry

    data class Single(override val first: ChangeEntry) : ChangeLine

    data class Repeated(val entries: List<ChangeEntry>) : ChangeLine {
        override val first: ChangeEntry get() = entries.first()
    }
}

/**
 * Collapses runs of more than [MAX_SINGLE] identical changes in a row, as the web does (`NM.groupRepeats`). Two changes
 * are identical when the same actor did the same operation on the same day. A change that can still be undone, or
 * that was refused, is never grouped, so each stays on its own to be kept or undone.
 */
object ChangeGroups {
    const val MAX_SINGLE = 3

    fun group(
        changes: List<ChangeEntry>,
        zone: ZoneId,
        undoable: (ChangeEntry) -> Boolean = { false }
    ): List<ChangeLine> {
        val lines = mutableListOf<ChangeLine>()
        var run = mutableListOf<ChangeEntry>()

        fun flush() {
            if (run.size >
                MAX_SINGLE
            ) {
                lines += ChangeLine.Repeated(run)
            } else {
                run.forEach { lines += ChangeLine.Single(it) }
            }
            run = mutableListOf()
        }
        changes.forEach { change ->
            if (run.isNotEmpty() && keyOf(run.first(), zone, undoable) != keyOf(change, zone, undoable)) flush()
            run += change
        }
        flush()
        return lines
    }

    private fun keyOf(change: ChangeEntry, zone: ZoneId, undoable: (ChangeEntry) -> Boolean): String =
        if (change.refused || undoable(change)) {
            "one:${change.id}"
        } else {
            listOf(dayOf(change.at, zone), change.actor, change.isAgent, change.op).joinToString("|")
        }

    private fun dayOf(at: String, zone: ZoneId): String = try {
        OffsetDateTime.parse(at).atZoneSameInstant(zone).toLocalDate().toString()
    } catch (_: DateTimeParseException) {
        at.take(DATE_LENGTH)
    }

    private const val DATE_LENGTH = 10
}
