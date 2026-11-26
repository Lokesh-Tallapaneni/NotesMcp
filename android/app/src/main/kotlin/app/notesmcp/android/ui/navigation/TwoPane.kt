package app.notesmcp.android.ui.navigation

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.width
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.Dp
import app.notesmcp.android.R
import app.notesmcp.android.ui.common.LocalOpenItem
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes

/** The list's share of the width beside an open item. */
private const val LIST_WEIGHT = 0.42f
private const val DETAIL_WEIGHT = 1f - LIST_WEIGHT

/** List and detail side by side: Tasks and Notes in a wide content area, with nothing deeper than one item open. */
object TwoPane {
    fun applies(destination: Destination, stack: List<DetailRoute>, width: Dp): Boolean =
        destination in PANED && width >= Sizes.twoPaneMin && stack.size <= 1 && stack.all { it is DetailRoute.Item }

    private val PANED = setOf(Destination.TASKS, Destination.NOTES)
}

/**
 * [list] on the left; [detail] on the right for the open item, or a hint to pick one. The open item's id is given to
 * the list ([LocalOpenItem]) so its row is marked.
 */
@Composable
fun TwoPaneLayout(
    destination: Destination,
    openItem: String?,
    list: @Composable () -> Unit,
    detail: @Composable () -> Unit
) {
    Row(Modifier.fillMaxSize()) {
        Box(Modifier.weight(LIST_WEIGHT).fillMaxHeight().testTag("pane-list")) {
            CompositionLocalProvider(LocalOpenItem provides openItem) { list() }
        }
        Box(Modifier.width(Sizes.hairline).fillMaxHeight().background(AppTheme.colors.line))
        Box(
            Modifier.weight(DETAIL_WEIGHT).fillMaxHeight().testTag("pane-detail"),
            contentAlignment = Alignment.Center
        ) {
            if (openItem != null) {
                detail()
            } else {
                EmptyState(
                    stringResource(
                        if (destination ==
                            Destination.NOTES
                        ) {
                            R.string.two_pane_pick_note
                        } else {
                            R.string.two_pane_pick_task
                        }
                    )
                )
            }
        }
    }
}
