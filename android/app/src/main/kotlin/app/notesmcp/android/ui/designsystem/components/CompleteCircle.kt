package app.notesmcp.android.ui.designsystem.components

import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.ui.designsystem.tokens.Sizes

/** True when a row draws the tap-to-complete circle: an open task whose caller can complete it. */
internal fun RowContent.showsCircle(onComplete: (() -> Unit)?): Boolean = onComplete != null && iconRes == null && !done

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
