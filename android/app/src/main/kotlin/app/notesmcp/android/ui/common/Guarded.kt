package app.notesmcp.android.ui.common

import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Box
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.ui.designsystem.components.LocalUnavailableGuard
import app.notesmcp.android.ui.designsystem.components.UnavailableGuard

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
    val unavailable = UnavailableGuard(
        reason = stringResource(R.string.a11y_unavailable),
        explainLabel = stringResource(R.string.a11y_explain_unavailable),
        onTap = onTapUnavailable
    )
    val tapUnavailable by rememberUpdatedState(onTapUnavailable)
    Box {
        // The dimmed control itself carries the reason and the action, so a screen reader meets one named target.
        CompositionLocalProvider(LocalUnavailableGuard provides unavailable) { content() }
        // A dimmed button swallows taps, so this layer on top carries the tap that explains why. It has no
        // semantics of its own: a screen reader meets the control, which has the label and the action.
        Box(
            Modifier
                .matchParentSize()
                .pointerInput(Unit) { detectTapGestures { tapUnavailable() } }
        )
    }
}
