package app.notesmcp.android.domain.task

import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.edit.LOCAL_SOURCE
import app.notesmcp.android.domain.model.TaskSummary

/** The columns of the Tasks board; overdue and waiting are badges on a card, since a move cannot make a task either. */
enum class BoardColumn { TODO, DOING, DONE }

/**
 * Tasks as a board, with the web's columns and moves: Doing is the tag "doing" on a local task and the label "doing"
 * in the other tool for a synced one. Completing and reopening alone stay the plain actions, so they can wait offline.
 */
object TaskBoard {
    const val DOING_TAG = "doing"

    /** The Done column lists the latest ones until "Show all". */
    const val DONE_SHOWN = 20

    fun isDoing(task: TaskSummary): Boolean = task.tags.any {
        it.removePrefix("#").equals(DOING_TAG, ignoreCase = true)
    }

    fun columnOf(task: TaskSummary): BoardColumn = when {
        task.done -> BoardColumn.DONE
        isDoing(task) -> BoardColumn.DOING
        else -> BoardColumn.TODO
    }

    fun split(rows: List<TaskSummary>): Map<BoardColumn, List<TaskSummary>> {
        val byColumn = rows.groupBy(::columnOf)
        return BoardColumn.entries.associateWith { byColumn[it].orEmpty() }
    }

    /** The change that moves [task] to [to]; null when it is there already. */
    fun moveTo(task: TaskSummary, to: BoardColumn): ItemAction? {
        val from = columnOf(task)
        if (from == to) return null
        val done = doneChange(from, to)
        val doing = doingChange(task, to)
        return when {
            doing != null -> ItemAction.BoardMove(done, doing, label = task.source != LOCAL_SOURCE)
            done == true -> ItemAction.Complete()
            else -> ItemAction.Reopen
        }
    }

    private fun doneChange(from: BoardColumn, to: BoardColumn): Boolean? = when {
        to == BoardColumn.DONE -> true
        from == BoardColumn.DONE -> false
        else -> null
    }

    /** Doing is added on the way into Doing and dropped on the way back to To do; finishing keeps it, as on the web. */
    private fun doingChange(task: TaskSummary, to: BoardColumn): Boolean? = when {
        to == BoardColumn.DOING && !isDoing(task) -> true
        to == BoardColumn.TODO && isDoing(task) -> false
        else -> null
    }
}
