package app.notesmcp.android.ui.navigation

import androidx.annotation.StringRes
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.width
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.key
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.max
import app.notesmcp.android.R
import app.notesmcp.android.ui.common.LocalOpenItem
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes

/** The list's share of the width beside an open item. */
private const val LIST_SHARE = 0.42f

/**
 * The two pages shown side by side: [list] on the left (null for the top-level screen) and [detail] on the right (null
 * while nothing is open, which shows a hint).
 */
data class PaneSplit(val list: DetailRoute?, val detail: DetailRoute?) {
    /** How many pages of the stack the list pane holds, so a page it opens replaces the one beside it. */
    val listDepth: Int get() = if (list == null) 0 else 1

    /** The open page's id, so its row in the list is marked; a new record's form has none. */
    val openId: String? get() = when (detail) {
        is DetailRoute.Item -> detail.id
        is DetailRoute.Project -> detail.id
        is DetailRoute.Record -> detail.id
        is DetailRoute.RecordType -> "${detail.projectId}/${detail.typeName}"
        is DetailRoute.RecordForm -> detail.recordId
        else -> null
    }
}

/**
 * List and detail side by side in a wide content area (Material's list-detail layout from its expanded width), one
 * level deep: an item beside Tasks, Notes, Inbox, Upcoming or Search; a project beside Projects; a record type beside
 * Records, then a record or its form beside the type. Deeper pages take the whole width again.
 */
object TwoPane {
    fun applies(destination: Destination, stack: List<DetailRoute>, width: Dp): Boolean =
        split(destination, stack, width) != null

    fun split(destination: Destination, stack: List<DetailRoute>, width: Dp): PaneSplit? {
        val opens = OPENS[destination]
        return when {
            opens == null || width < Sizes.twoPaneMin -> null
            stack.isEmpty() -> PaneSplit(null, null)
            stack.size == 1 && opens(stack[0]) -> PaneSplit(null, stack[0])
            destination == Destination.RECORDS && stack[0] is DetailRoute.RecordType && besideType(stack.drop(1)) ->
                PaneSplit(stack[0], stack.last())
            else -> null
        }
    }

    /** What the pane beside the list asks for while nothing is open. */
    @StringRes
    fun hint(destination: Destination, split: PaneSplit): Int = when {
        split.list is DetailRoute.RecordType -> R.string.two_pane_pick_record
        destination == Destination.NOTES -> R.string.two_pane_pick_note
        destination == Destination.SEARCH -> R.string.two_pane_pick_result
        destination == Destination.PROJECTS -> R.string.two_pane_pick_project
        destination == Destination.RECORDS -> R.string.two_pane_pick_record_type
        else -> R.string.two_pane_pick_task
    }

    /**
     * Beside a record type: a record, a new record's form, or a record's edit form over that record (so Back after
     * editing shows the record again, still beside its list).
     */
    private fun besideType(pages: List<DetailRoute>): Boolean = when (pages.size) {
        1 -> pages[0] is DetailRoute.Record || pages[0] is DetailRoute.RecordForm
        2 -> pages[0] is DetailRoute.Record && pages[1] is DetailRoute.RecordForm
        else -> false
    }

    private val item: (DetailRoute) -> Boolean = { it is DetailRoute.Item }
    private val OPENS: Map<Destination, (DetailRoute) -> Boolean> = mapOf(
        Destination.TODAY to item,
        Destination.TASKS to item,
        Destination.NOTES to item,
        Destination.INBOX to item,
        Destination.UPCOMING to item,
        Destination.SEARCH to item,
        Destination.PROJECTS to { it is DetailRoute.Project },
        Destination.RECORDS to { it is DetailRoute.RecordType }
    )
}

/** One pane's page: [key] names the page itself, wherever it is drawn (a route's place in the stack). */
class TwoPaneSlot(val key: Any, val content: @Composable () -> Unit)

/**
 * [list] on the left; [detail] on the right for the open page, or [hint] while none is. The open page's id is given to
 * the list ([LocalOpenItem]) so its row is marked.
 *
 * Both panes are drawn by one keyed loop, so a page that moves from one pane to the other (a record type pushed left
 * when a record opens beside it, and back on Back) is the same page moved, keeping its filter, its view and its scroll.
 */
@Composable
fun TwoPaneLayout(@StringRes hint: Int, openItem: String?, list: TwoPaneSlot, detail: TwoPaneSlot?) {
    val slots = listOf(list, detail ?: TwoPaneSlot(HINT_KEY) { EmptyState(stringResource(hint)) })
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val listWidth = max(Sizes.listPaneMin, maxWidth * LIST_SHARE)
        Row(Modifier.fillMaxSize()) {
            slots.forEachIndexed { index, slot ->
                key(slot.key) {
                    Box(
                        (if (index == 0) Modifier.width(listWidth) else Modifier.weight(1f)).fillMaxHeight()
                            .testTag(if (index == 0) "pane-list" else "pane-detail"),
                        contentAlignment = if (index == 0) Alignment.TopStart else Alignment.Center
                    ) {
                        CompositionLocalProvider(LocalOpenItem provides openItem) { slot.content() }
                    }
                }
                if (index == 0) Box(Modifier.width(Sizes.hairline).fillMaxHeight().background(AppTheme.colors.line))
            }
        }
    }
}

private const val HINT_KEY = "two-pane-hint"
