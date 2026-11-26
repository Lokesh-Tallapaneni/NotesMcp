package app.notesmcp.android.domain.task

import app.notesmcp.android.domain.model.TaskSummary

/** The rows to list for a filter: the phone's own matches, plus what only the server found. */
data class MergedRows(val rows: List<TaskSummary>, val fromServer: Int)

/**
 * Hybrid task filter. The phone filters the rows it holds at once ([local]); the server's answer for the same text
 * ([found]) only adds the matches the phone does not hold, after them, so rows already on screen never move. An
 * answer for an older text is ignored (the latest query wins), and without text or an answer the local rows stand.
 */
object TaskSearchMerge {
    fun merge(
        local: List<TaskSummary>,
        loadedIds: Set<String>,
        found: TaskSearchPage?,
        text: String,
        keep: (TaskSummary) -> Boolean
    ): MergedRows {
        val current = text.trim()
        if (current.isEmpty() || found == null || found.text != current) return MergedRows(local, 0)
        // Only tasks the phone has not loaded: one it holds but did not match stays as the phone decided.
        val extra = found.rows.filter { it.id !in loadedIds && keep(it) }
        return if (extra.isEmpty()) MergedRows(local, 0) else MergedRows(local + extra, extra.size)
    }
}
