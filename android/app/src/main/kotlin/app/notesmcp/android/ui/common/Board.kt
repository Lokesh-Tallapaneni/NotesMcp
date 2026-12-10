package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import app.notesmcp.android.R
import app.notesmcp.android.domain.format.Markdown
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.Panel
import app.notesmcp.android.ui.designsystem.components.TouchTarget
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Motion
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** One card: a title and, when it says something, one muted line under it. */
data class BoardCard(val id: String, val title: String, val detail: String? = null)

/** A link under a column's cards: "Show all 40", "Show 12 done", or the next page of a records column. */
data class BoardMore(val label: String, val onClick: () -> Unit)

/** A column: [total] counts every card it holds, including ones not read yet; [limit] cards show before "Show all". */
data class BoardLane(
    val key: String,
    val label: String,
    val total: Int,
    val cards: List<BoardCard>,
    val more: BoardMore? = null,
    val limit: Int = LANE_SHOWN,
    /** False for a column no card can be moved into (a records board's "Other values"); "Move to" leaves it out. */
    val takesMoves: Boolean = true
) {
    val isEmpty: Boolean get() = cards.isEmpty() && more == null
}

/**
 * Columns side by side that scroll sideways, one and a bit on a phone so the next column shows it is there.
 * A tap opens a card; a long-press asks where to move it, since dragging across a narrow screen is not reliable.
 */
@Composable
fun Board(lanes: List<BoardLane>, moves: BoardMoves, onOpen: (String) -> Unit, onMove: (BoardCard, String) -> Unit) {
    var expanded by rememberSaveable { mutableStateOf(emptyList<String>()) }
    BoxWithConstraints(Modifier.fillMaxWidth()) {
        val laneWidth = minOf(maxWidth * LANE_SHARE, LANE_MAX_WIDTH)
        LazyRow(
            contentPadding = PaddingValues(horizontal = Spacing.lg, vertical = Spacing.sm),
            horizontalArrangement = Arrangement.spacedBy(Spacing.md)
        ) {
            items(lanes, key = { it.key }) { lane ->
                val open = lane.key in expanded
                // An empty column is only its header, as on the web; neighbours slide over when one empties.
                val width = if (lane.isEmpty) {
                    Modifier.widthIn(min = EMPTY_LANE_MIN_WIDTH, max = laneWidth)
                } else {
                    Modifier.width(laneWidth)
                }
                val placement = if (AppTheme.reduceMotion) null else Motion.movement<IntOffset>(reduced = false)
                val modifier = Modifier.animateItem(fadeInSpec = null, placementSpec = placement, fadeOutSpec = null)
                    .then(width)
                    .testTag("lane:${lane.key}")
                Lane(lane, open, modifier, onOpen, { card ->
                    moves.ask(BoardMoveAsk(card, lane.key, lanes, onMove))
                }) { expanded = expanded + lane.key }
            }
        }
    }
}

internal data class BoardMoveAsk(
    val card: BoardCard,
    val from: String,
    val lanes: List<BoardLane>,
    val onMove: (BoardCard, String) -> Unit
)

/**
 * The card a long-press asked to move. A board scrolls inside a screen's list, where a sheet has no height to take,
 * so the screen draws [BoardMoveSheet] in its own overlay layer, as it does its other sheets.
 */
@Stable
class BoardMoves {
    internal var asked by mutableStateOf<BoardMoveAsk?>(null)
        private set
    internal var open by mutableStateOf(false)
        private set

    internal fun ask(ask: BoardMoveAsk) {
        asked = ask
        open = true
    }

    internal fun close() {
        open = false
    }
}

@Composable
fun rememberBoardMoves(): BoardMoves = remember { BoardMoves() }

/** "Move to…" for the card [moves] holds; it keeps the last card while it slides away. */
@Composable
fun BoardMoveSheet(moves: BoardMoves) {
    val ask = moves.asked
    MoveSheet(moves.open, ask, moves::close)
}

@Composable
private fun Lane(
    lane: BoardLane,
    expanded: Boolean,
    modifier: Modifier,
    onOpen: (String) -> Unit,
    onLongPress: (BoardCard) -> Unit,
    onShowAll: () -> Unit
) {
    Column(modifier, verticalArrangement = Arrangement.spacedBy(Spacing.sm)) {
        Row(Modifier.padding(top = Spacing.sm), horizontalArrangement = Arrangement.spacedBy(Spacing.sm)) {
            AppText(lane.label, style = AppTheme.type.bodyStrong)
            AppText(lane.total.toString(), style = AppTheme.type.secondary, color = AppTheme.colors.ink3)
        }
        val shown = if (expanded) lane.cards else lane.cards.take(lane.limit)
        shown.forEach { CardView(it, onOpen, onLongPress) }
        if (shown.size < lane.cards.size) {
            AppButton(stringResource(R.string.board_show_all, lane.cards.size), onShowAll, style = ButtonStyle.LINK)
        } else {
            lane.more?.let { AppButton(it.label, it.onClick, style = ButtonStyle.LINK) }
        }
    }
}

@Composable
private fun CardView(card: BoardCard, onOpen: (String) -> Unit, onLongPress: (BoardCard) -> Unit) {
    TouchTarget(
        onClick = { onOpen(card.id) },
        onLongClick = { onLongPress(card) },
        onLongClickLabel = stringResource(R.string.board_move_to)
    ) {
        Panel(Modifier.fillMaxWidth(), padding = PaddingValues(Spacing.md)) {
            AppText(Markdown.plainTitle(card.title), maxLines = CARD_TITLE_LINES)
            card.detail?.let {
                AppText(it, style = AppTheme.type.secondary, color = AppTheme.colors.ink3, maxLines = 1)
            }
        }
    }
}

/** "Move to…": every column a card can go to, the one it is in marked; choosing that one just closes the sheet. */
@Composable
private fun MoveSheet(visible: Boolean, ask: BoardMoveAsk?, onClose: () -> Unit) {
    BottomSheet(visible = visible && ask != null, onDismiss = onClose) {
        if (ask == null) return@BottomSheet
        SheetTitle(stringResource(R.string.board_move_to))
        AppText(Markdown.plainTitle(ask.card.title), style = AppTheme.type.secondary, maxLines = 2)
        ask.lanes.filter { it.takesMoves || it.key == ask.from }.forEach { lane ->
            val here = lane.key == ask.from
            val label = if (here) stringResource(R.string.board_here_now, lane.label) else lane.label
            ChoiceButton(label, selected = here) {
                onClose()
                if (!here) ask.onMove(ask.card, lane.key)
            }
        }
    }
}

/** A column lists this many cards until "Show all". */
const val LANE_SHOWN = 50

private const val LANE_SHARE = 0.85f
private val LANE_MAX_WIDTH = 320.dp

// An empty column keeps enough width to read as a column of its own beside the next header.
private val EMPTY_LANE_MIN_WIDTH = 120.dp
private const val CARD_TITLE_LINES = 3
