package app.notesmcp.android.ui.common

import androidx.compose.runtime.Composable
import androidx.compose.runtime.compositionLocalOf
import app.notesmcp.android.core.settings.SwipeAction
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.core.time.SystemAppClock
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.swipe.toItemAction
import app.notesmcp.android.ui.designsystem.components.SwipeRow
import java.time.ZoneId

/**
 * What the two swipe directions do on this phone (Settings > Swipe actions), and the app's clock, so a swipe's
 * "tomorrow" is the same day the Snooze and Due sheets offer.
 */
data class SwipeConfig(val start: SwipeAction, val end: SwipeAction, val clock: AppClock = SystemAppClock)

val LocalSwipeConfig = compositionLocalOf { SwipeConfig(SwipeAction.DEFAULT_START, SwipeAction.DEFAULT_END) }

/**
 * Wraps a task row so it can be swiped, running the chosen action through [run]. Rows that cannot be edited
 * (view-only key, a local draft, while selecting) are left as plain rows.
 */
@Composable
fun SwipeableTaskRow(
    enabled: Boolean,
    run: (ItemAction) -> Unit,
    dueAt: String? = null,
    content: @Composable () -> Unit
) {
    val config = LocalSwipeConfig.current
    val zone = LocalServerZone.current ?: ZoneId.systemDefault()
    SwipeRow(
        startAction = config.start,
        endAction = config.end,
        enabled = enabled,
        onSwipe = { action -> action.toItemAction(config.clock.now(), zone, dueAt)?.let(run) }
    ) { content() }
}
