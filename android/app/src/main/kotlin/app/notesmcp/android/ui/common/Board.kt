package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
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
    val limit: Int = LANE_SHOWN
)

/**
 * Columns side by side that scroll sideways, one and a bit on a phone so the next column shows it is there.
 * A tap opens a card; a long-press asks where to move it, since dragging across a narrow screen is not reliable.
 */
@Composable
fun Board(lanes: List<BoardLane>, onOpen: (String) -> Unit, onMove: (BoardCard, String) -> Unit) {
    var moving by rememberSaveable { mutableStateOf<String?>(null) }
    var expanded by rememberSaveable { mutableStateOf(emptyList<String>()) }
    BoxWithConstraints(Modifier.fillMaxWidth()) {
        val laneWidth = minOf(maxWidth * LANE_SHARE, LANE_MAX_WIDTH)
        LazyRow(
            contentPadding = PaddingValues(horizontal = Spacing.lg, vertical = Spacing.sm),
            horizontalArrangement = Arrangement.spacedBy(Spacing.md)
        ) {
            items(lanes, key = { it.key }) { lane ->
                val open = lane.key in expanded
                Lane(lane, open, Modifier.width(laneWidth), onOpen, {
                    moving = it.id
                }) { expanded = expanded + lane.key }
            }
        }
    }
    val card = moving?.let { id -> lanes.firstNotNullOfOrNull { lane -> lane.cards.firstOrNull { it.id == id } } }
    val from = moving?.let { id -> lanes.firstOrNull { lane -> lane.cards.any { it.id == id } }?.key }
    MoveSheet(card, from, lanes, { moving = null }) { to -> card?.let { onMove(it, to) } }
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
        if (lane.cards.isEmpty() && lane.more == null) {
            AppText(
                stringResource(R.string.board_empty_column, lane.label),
                style = AppTheme.type.secondary,
                color = AppTheme.colors.ink3
            )
        }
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

/** "Move to…": every column, the one it is in marked; choosing that one just closes the sheet. */
@Composable
private fun MoveSheet(
    card: BoardCard?,
    from: String?,
    lanes: List<BoardLane>,
    onClose: () -> Unit,
    onPick: (String) -> Unit
) {
    BottomSheet(visible = card != null, onDismiss = onClose) {
        SheetTitle(stringResource(R.string.board_move_to))
        card?.let { AppText(Markdown.plainTitle(it.title), style = AppTheme.type.secondary, maxLines = 2) }
        lanes.forEach { lane ->
            val here = lane.key == from
            val label = if (here) stringResource(R.string.board_here_now, lane.label) else lane.label
            ChoiceButton(label, selected = here) {
                onClose()
                if (!here) onPick(lane.key)
            }
        }
    }
}

/** A column lists this many cards until "Show all". */
const val LANE_SHOWN = 50

private const val LANE_SHARE = 0.85f
private val LANE_MAX_WIDTH = 320.dp
private const val CARD_TITLE_LINES = 3
