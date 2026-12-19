package app.notesmcp.android.ui.designsystem.components

import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsFocusedAsState
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.selection.triStateToggleable
import androidx.compose.runtime.Composable
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.disabled
import androidx.compose.ui.semantics.onClick
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.state.ToggleableState
import androidx.compose.ui.unit.dp
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Motion
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes

private const val DISABLED_ALPHA = 0.5f

/** How strongly a pressed control or row shows the selection colour. */
internal const val PRESSED_ALPHA = 0.4f

/** What a dimmed control tells a screen reader: why it is off and what a double tap does instead. */
class UnavailableGuard(val reason: String, val explainLabel: String, val onTap: () -> Unit)

/** Set around a control that is dimmed because the action is not available; the control's own node carries it. */
val LocalUnavailableGuard = compositionLocalOf<UnavailableGuard?> { null }

/** Pressed state of an interaction source as Compose state. */
@Composable
fun MutableInteractionSource.pressed(): Boolean = collectIsPressedAsState().value

/** Draws the 2 dp ink focus ring (visible for keyboard and switch users) when [source] is focused. */
@Composable
fun Modifier.focusRing(source: MutableInteractionSource, shape: Shape): Modifier {
    val focused by source.collectIsFocusedAsState()
    return if (focused) border(Sizes.focusRing, AppTheme.colors.accent, shape) else this
}

/** The rows' pressed tint as a state layer behind a control, shown as soon as the finger is down. */
@Composable
private fun Modifier.pressedTint(source: MutableInteractionSource): Modifier {
    val pressed = source.pressed()
    val tint by animateColorAsState(
        if (pressed) AppTheme.colors.selected.copy(alpha = PRESSED_ALPHA) else Color.Transparent,
        Motion.feedback(),
        label = "pressTint"
    )
    return background(tint, Radii.control)
}

/** Dims a control that cannot be used; the colours do not change, as on the web. */
fun Modifier.disabledLook(enabled: Boolean): Modifier = if (enabled) this else alpha(DISABLED_ALPHA)

/** One-dp downward nudge while pressed: the web press feedback. Skipped when animations are removed. */
@Composable
fun Modifier.pressOffset(pressed: Boolean): Modifier {
    val reduce = AppTheme.reduceMotion
    return graphicsLayer { translationY = if (pressed && !reduce) 1.dp.toPx() else 0f }
}

/**
 * Wraps [content] in a tap target of at least 48 dp while the visible control can be smaller.
 * Everything tappable goes through this so the touch-size rule cannot be forgotten; it also draws the focus ring
 * unless the caller draws its own ([showFocusRing] = false), and a pressed tint over the target unless the caller
 * draws its own press feedback ([pressFeedback] = false), so a tap on a slow network never looks ignored.
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun TouchTarget(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    role: Role = Role.Button,
    interactionSource: MutableInteractionSource = remember { MutableInteractionSource() },
    onLongClick: (() -> Unit)? = null,
    onLongClickLabel: String? = null,
    toggleState: ToggleableState? = null,
    selected: Boolean? = null,
    description: String? = null,
    showFocusRing: Boolean = true,
    pressFeedback: Boolean = true,
    content: @Composable () -> Unit
) {
    val guard = LocalUnavailableGuard.current
    val usable = enabled && guard == null
    Box(
        modifier = modifier
            .heightIn(min = Sizes.touchTarget)
            .widthIn(min = Sizes.touchTarget)
            .then(if (showFocusRing) Modifier.focusRing(interactionSource, Radii.control) else Modifier)
            .then(if (pressFeedback && usable) Modifier.pressedTint(interactionSource) else Modifier)
            .then(
                // A switch, checkbox or radio is toggleable, so accessibility reports it checkable and on or off.
                if (toggleState != null) {
                    Modifier.triStateToggleable(
                        state = toggleState,
                        interactionSource = interactionSource,
                        indication = null,
                        enabled = usable,
                        role = role,
                        onClick = onClick
                    )
                } else {
                    Modifier.combinedClickable(
                        interactionSource = interactionSource,
                        indication = null,
                        enabled = usable,
                        role = role,
                        onClick = onClick,
                        onLongClick = onLongClick,
                        onLongClickLabel = onLongClickLabel
                    )
                }
            )
            .semantics {
                if (!usable) disabled()
                if (guard != null) {
                    stateDescription = guard.reason
                    onClick(label = guard.explainLabel) {
                        guard.onTap()
                        true
                    }
                }
                selected?.let { this.selected = it }
                description?.let { contentDescription = it }
            },
        contentAlignment = Alignment.Center
    ) { content() }
}
