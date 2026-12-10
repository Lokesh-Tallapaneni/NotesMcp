package app.notesmcp.android.ui.feature.tasks

import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.task.BoardColumn
import app.notesmcp.android.domain.task.TaskBoard
import app.notesmcp.android.ui.common.Board
import app.notesmcp.android.ui.common.BoardCard
import app.notesmcp.android.ui.common.BoardLane
import app.notesmcp.android.ui.common.BoardMore
import app.notesmcp.android.ui.common.BoardMoves
import app.notesmcp.android.ui.common.LANE_SHOWN
import app.notesmcp.android.ui.common.toRowContent

/** The Tasks list as To do, Doing and Done; a move is the same change, toast and Undo as a swipe on the list. */
@Composable
internal fun TaskBoardView(
    state: TasksUiState.Content,
    moves: BoardMoves,
    onEvent: (TasksUiEvent) -> Unit,
    onOpenItem: (String) -> Unit,
    onBatch: (BatchEvent) -> Unit
) {
    val split = TaskBoard.split(state.rows)
    // Done tasks are read only with "Show done"; until then the column offers them instead of looking empty.
    val hiddenDone = state.totals.done.takeIf { !state.query.showDone && it > 0 }
    val showDone = hiddenDone?.let { count ->
        BoardMore(stringResource(R.string.board_show_done, count)) { onEvent(TasksUiEvent.ShowDoneChanged(true)) }
    }
    val lanes = BoardColumn.entries.map { column ->
        val tasks = split.getValue(column)
        val done = column == BoardColumn.DONE
        BoardLane(
            key = column.name,
            label = stringResource(column.label()),
            total = if (done && hiddenDone != null) hiddenDone else tasks.size,
            cards = tasks.map { it.card() },
            more = if (done) showDone else null,
            limit = if (done) TaskBoard.DONE_SHOWN else LANE_SHOWN
        )
    }
    Board(lanes, moves, onOpenItem) { card, to ->
        val task = state.rows.firstOrNull { it.id == card.id } ?: return@Board
        TaskBoard.moveTo(task, BoardColumn.valueOf(to))?.let { onBatch(BatchEvent.RunOn(task.id, it, task.title)) }
    }
}

/** Due first, then the project and the rest of the row's words; the column already says Doing, so no tags. */
@Composable
private fun TaskSummary.card(): BoardCard {
    val row = toRowContent(showTags = false)
    val detail = (listOfNotNull(row.due) + row.meta).joinToString(" · ").ifEmpty { null }
    return BoardCard(id, title, detail)
}

private fun BoardColumn.label(): Int = when (this) {
    BoardColumn.TODO -> R.string.board_todo
    BoardColumn.DOING -> R.string.board_doing
    BoardColumn.DONE -> R.string.board_done
}
