package app.notesmcp.android.ui.common

import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Box
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.onClick
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import app.notesmcp.android.R

/**
 * Shows [content] as it is while [available]; otherwise keeps it visible but turns a tap on it into
 * [onTapUnavailable] so the user is told why (spec section 8) instead of nothing happening.
 */
@Composable
fun Guarded(available: Boolean, onTapUnavailable: () -> Unit, content: @Composable () -> Unit) {
    if (available) {
        content()
        return
    }
    val reason = stringResource(R.string.a11y_unavailable)
    val explain = stringResource(R.string.a11y_explain_unavailable)
    Box(
        Modifier.semantics(mergeDescendants = true) {
            stateDescription = reason
            // Set here, on the merged node, so a screen reader offers it however the children merge.
            onClick(label = explain) {
                onTapUnavailable()
                true
            }
        }
    ) {
        content()
        // A dimmed button swallows taps, so this layer on top carries the tap that explains why.
        Box(
            Modifier
                .matchParentSize()
                .clickable(
                    interactionSource = remember { MutableInteractionSource() },
                    indication = null,
                    onClickLabel = explain
                ) {
                    onTapUnavailable()
                }
        )
    }
}
