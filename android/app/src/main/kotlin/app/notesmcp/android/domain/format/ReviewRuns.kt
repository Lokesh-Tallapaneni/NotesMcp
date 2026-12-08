package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.ChangeEntry
import java.time.Duration
import java.time.OffsetDateTime

/**
 * Review changes in runs: one actor's changes made within two minutes of each other, newest first, as the web's
 * `NM.groupRuns` builds them, so a run can be kept or undone with one tap ("Keep 6", "Undo 6").
 */
object ReviewRuns {
    /** The web's `NM.RUN_GAP_MS`. */
    val GAP: Duration = Duration.ofMinutes(2)

    fun group(changes: List<ChangeEntry>): List<List<ChangeEntry>> {
        val runs = mutableListOf<MutableList<ChangeEntry>>()
        changes.forEach { change ->
            val last = runs.lastOrNull()
            if (last != null && last.first().actor == change.actor && near(last.last(), change)) {
                last += change
            } else {
                runs += mutableListOf(change)
            }
        }
        return runs
    }

    private fun near(older: ChangeEntry, change: ChangeEntry): Boolean {
        val gap = runCatching { Duration.between(OffsetDateTime.parse(change.at), OffsetDateTime.parse(older.at)) }
            .getOrNull() ?: return false
        return gap.abs() <= GAP
    }
}
