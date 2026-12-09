package app.notesmcp.android.domain.task

import app.notesmcp.android.domain.model.TaskSummary

/** The rows to list for a filter: the phone's own matches, plus what only the server found. */
data class MergedRows(val rows: List<TaskSummary>, val fromServer: Int)

/**
 * Hybrid task filter. The phone filters the rows it holds at once ([local]); the server's answer to the same
 * question ([found] for [asked]) only adds the matches the phone does not hold, after them, so rows already on
 * screen never move. An answer to an older question is ignored (the latest query wins), and with nothing asked the
 * local rows stand.
 */
object TaskSearchMerge {
    fun merge(
        local: List<TaskSummary>,
        loadedIds: Set<String>,
        found: TaskSearchPage?,
        asked: TaskServerQuery?,
        keep: (TaskSummary) -> Boolean
    ): MergedRows {
        if (asked == null || found == null || found.asked != asked) return MergedRows(local, 0)
        // Only tasks the phone has not loaded: one it holds but did not match stays as the phone decided.
        val extra = found.rows.filter { it.id !in loadedIds && keep(it) }
        return if (extra.isEmpty()) MergedRows(local, 0) else MergedRows(local + extra, extra.size)
    }
}
