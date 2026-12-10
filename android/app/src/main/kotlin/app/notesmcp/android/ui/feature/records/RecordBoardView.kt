package app.notesmcp.android.ui.feature.records

import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.record.RecordBoard
import app.notesmcp.android.domain.record.RecordBoardColumn
import app.notesmcp.android.ui.common.Board
import app.notesmcp.android.ui.common.BoardCard
import app.notesmcp.android.ui.common.BoardLane
import app.notesmcp.android.ui.common.BoardMore
import app.notesmcp.android.ui.common.ErrorState
import app.notesmcp.android.ui.common.LoadingRows
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.common.openingFrom
import app.notesmcp.android.ui.designsystem.components.ToastHost
import app.notesmcp.android.ui.designsystem.components.ToastMessage

/** A type's records as columns of one enum field; each column pages on its own, as on the web. */
@Composable
internal fun RecordBoardView(state: RecordBoardState, board: RecordBoardViewModel, onOpenRecord: (String) -> Unit) {
    state.error?.let {
        ErrorState(it, board::reload)
        return
    }
    if (state.columns.isEmpty()) {
        LoadingRows()
        return
    }
    val empty = RecordBoardColumn(0, emptyList(), null)
    val ids = state.keys.flatMap { key -> state.columns[key]?.cards.orEmpty().map { it.id } }
    val open = openingFrom(ids, onOpenRecord)
    val lanes = state.keys.map { key ->
        val column = state.columns[key] ?: empty
        val left = column.total - column.cards.size
        BoardLane(
            key = key,
            label = laneLabel(key),
            total = column.total,
            cards = column.cards.map { BoardCard(it.id, it.title, it.detail) },
            more = column.next?.let {
                BoardMore(pluralStringResource(R.plurals.load_more, left, left)) { board.loadMore(key) }
            },
            limit = Int.MAX_VALUE
        )
    }
    Board(lanes, open) { card, to -> board.move(card.id, to) }
}

/** "Moved to Won: Acme", with Undo; a stale or refused move names the record and says why it stayed. */
@Composable
internal fun RecordBoardToast(notice: RecordBoardNotice?, board: RecordBoardViewModel, modifier: Modifier = Modifier) {
    val text = when (notice) {
        null -> ""
        is RecordBoardNotice.Moved -> stringResource(R.string.board_moved_to, laneLabel(notice.to), notice.title)
        is RecordBoardNotice.Stale -> stringResource(R.string.board_move_stale, notice.title)
        is RecordBoardNotice.Failed ->
            stringResource(R.string.board_move_failed, notice.title, notice.error.message())
    }
    ToastHost(
        message = notice?.let { shown ->
            val undo = (shown as? RecordBoardNotice.Moved)?.takeIf { it.undoTo != null }
            ToastMessage(shown.id, text, undo = undo?.let { { board.undo(it.id) } })
        },
        onDismiss = board::dismissNotice,
        modifier = modifier
    )
}

@Composable
private fun laneLabel(key: String): String =
    if (key == RecordBoard.NO_VALUE) stringResource(R.string.board_no_value) else key
