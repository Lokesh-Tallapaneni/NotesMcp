package app.notesmcp.android.ui.designsystem.components

import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animate
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.Orientation
import androidx.compose.foundation.gestures.draggable
import androidx.compose.foundation.gestures.rememberDraggableState
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import app.notesmcp.android.R
import app.notesmcp.android.core.settings.SwipeAction
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Motion
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import kotlin.math.abs
import kotlin.math.roundToInt
import kotlin.math.sign

private const val TRIGGER_FRACTION = 0.4f
private val MIN_TRIGGER = 96.dp

@Composable
fun SwipeAction.label(): String = stringResource(
    when (this) {
        SwipeAction.NONE -> R.string.swipe_none
        SwipeAction.COMPLETE -> R.string.swipe_complete
        SwipeAction.SNOOZE_TOMORROW -> R.string.swipe_snooze_tomorrow
        SwipeAction.DUE_TOMORROW -> R.string.swipe_due_tomorrow
        SwipeAction.ARCHIVE -> R.string.swipe_archive
    }
)

/** One swipe direction: the words shown under the row as it moves (and read by TalkBack), and what it runs. */
data class SwipeChoice(val label: String, val run: () -> Unit)

/**
 * Lets a task row be swiped: to the right runs [startAction], to the left [endAction], as chosen in Settings. Rows
 * that cannot be edited pass [enabled] false and stay plain.
 */
@Composable
fun SwipeRow(
    startAction: SwipeAction,
    endAction: SwipeAction,
    enabled: Boolean,
    onSwipe: (SwipeAction) -> Unit,
    modifier: Modifier = Modifier,
    content: @Composable () -> Unit
) {
    SwipeRow(startAction.choice(enabled, onSwipe), endAction.choice(enabled, onSwipe), modifier, content)
}

@Composable
private fun SwipeAction.choice(enabled: Boolean, onSwipe: (SwipeAction) -> Unit): SwipeChoice? =
    if (enabled && this != SwipeAction.NONE) SwipeChoice(label()) { onSwipe(this) } else null

/** Whether the row may move to [next]: a side with no choice stays put. */
private fun canMove(next: Float, start: SwipeChoice?, end: SwipeChoice?): Boolean = when {
    next > 0f -> start != null
    next < 0f -> end != null
    else -> true
}

/**
 * Lets a row be swiped: to the right runs [start], to the left [end]; a null side does not move. A swipe past 40%
 * of the row (or 96 dp) runs the choice once and the row springs back; the caller's data change removes it, and its
 * Undo brings it back. The same choices are TalkBack custom actions by their words, so no gesture is required.
 */
@Composable
fun SwipeRow(
    start: SwipeChoice?,
    end: SwipeChoice?,
    modifier: Modifier = Modifier,
    content: @Composable () -> Unit
) {
    if (start == null && end == null) {
        Box(modifier) { content() }
        return
    }
    // Plain state read only where the row is placed, so a drag moves the row without recomposing it.
    var offset by remember { mutableFloatStateOf(0f) }
    val minTrigger = with(LocalDensity.current) { MIN_TRIGGER.toPx() }
    val width = remember { floatArrayOf(0f) }
    // Composition reads only which side shows and whether letting go now would act; each changes a few times a swipe.
    val side by remember { derivedStateOf { offset.sign } }
    val past by remember(minTrigger) {
        derivedStateOf { abs(offset) >= maxOf(width[0] * TRIGGER_FRACTION, minTrigger) }
    }
    val chosen = if (side >= 0f) start else end
    val pageColor = AppTheme.colors.bg
    val reduce = AppTheme.reduceMotion
    val haptic = LocalHapticFeedback.current
    // One tick as the trigger point is crossed, so the person knows letting go will act.
    LaunchedEffect(past) { if (past) haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove) }
    val reveal by animateColorAsState(
        if (past) AppTheme.colors.accentSoft else AppTheme.colors.selected,
        Motion.feedback(),
        label = "swipeReveal"
    )
    val spoken = listOfNotNull(start, end).map { choice ->
        CustomAccessibilityAction(choice.label) {
            choice.run()
            true
        }
    }
    Box(
        modifier
            .fillMaxWidth()
            .semantics { customActions = spoken }
            .draggable(
                orientation = Orientation.Horizontal,
                state = rememberDraggableState { delta ->
                    // A side with no choice does not move, so the row never shows a swipe that does nothing.
                    val next = offset + delta
                    if (canMove(next, start, end)) offset = next
                },
                onDragStopped = {
                    if (past) chosen?.run?.invoke()
                    if (reduce) {
                        offset = 0f
                    } else {
                        animate(offset, 0f) { value, _ -> offset = value }
                    }
                }
            )
    ) {
        if (side != 0f && chosen != null) {
            Box(
                Modifier.matchParentSize().background(reveal).padding(horizontal = Spacing.lg),
                contentAlignment = if (side > 0f) Alignment.CenterStart else Alignment.CenterEnd
            ) { AppText(chosen.label, style = AppTheme.type.bodyStrong) }
        }
        Box(
            Modifier
                .fillMaxWidth()
                .offset { IntOffset(offset.roundToInt(), 0) }
                // Covers the action only while the row slides, in the page colour, so a resting row is not a band.
                .drawBehind { if (offset != 0f) drawRect(pageColor) }
                .onSizeChanged { width[0] = it.width.toFloat() }
        ) { content() }
    }
}
