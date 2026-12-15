package app.notesmcp.android.ui.designsystem.components

import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.ui.designsystem.tokens.Sizes

/**
 * True when a row keeps the circle's 48 dp lane: a task in a list whose tasks can be completed. The lane stays while
 * the circle cannot be tapped (selecting, busy) and on done rows, so a title never moves between rows or states.
 */
internal fun RowContent.keepsLane(completeLane: Boolean): Boolean = completeLane && iconRes == null

/** True when the lane's circle completes the task on a tap: an open task and an action to run. */
internal fun RowContent.tapsToComplete(completeLane: Boolean, onComplete: (() -> Unit)?): Boolean =
    keepsLane(completeLane) && !done && onComplete != null

/**
 * The 48 dp target at the start of a task row that completes it in one tap, named "Complete: <title>" as the web's
 * button is. It is its own node beside the row's, so opening the row and completing it stay two actions.
 */
@Composable
internal fun CompleteCircle(
    title: String,
    onComplete: () -> Unit,
    modifier: Modifier = Modifier,
    content: @Composable () -> Unit = {}
) {
    TouchTarget(
        onComplete,
        modifier.size(Sizes.touchTarget),
        description = stringResource(R.string.row_complete, title),
        content = content
    )
}
