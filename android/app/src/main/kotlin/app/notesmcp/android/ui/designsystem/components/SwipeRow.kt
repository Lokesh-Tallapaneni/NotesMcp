package app.notesmcp.android.ui.designsystem.components

import androidx.compose.animation.core.Animatable
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.Orientation
import androidx.compose.foundation.gestures.draggable
import androidx.compose.foundation.gestures.rememberDraggableState
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import app.notesmcp.android.R
import app.notesmcp.android.core.settings.SwipeAction
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import kotlin.math.abs
import kotlin.math.roundToInt
import kotlinx.coroutines.launch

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
    val offset = remember { Animatable(0f) }
    val scope = rememberCoroutineScope()
    val minTrigger = with(LocalDensity.current) { MIN_TRIGGER.toPx() }
    val width = remember { floatArrayOf(0f) }
    val chosen = if (offset.value >= 0f) start else end
    val reduce = AppTheme.reduceMotion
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
                    val next = offset.value + delta
                    if (canMove(next, start, end)) scope.launch { offset.snapTo(next) }
                },
                onDragStopped = {
                    val past = abs(offset.value) >= maxOf(width[0] * TRIGGER_FRACTION, minTrigger)
                    val choice = if (offset.value >= 0f) start else end
                    if (past) choice?.run?.invoke()
                    if (reduce) offset.snapTo(0f) else offset.animateTo(0f)
                }
            )
    ) {
        if (offset.value != 0f && chosen != null) {
            Box(
                Modifier.matchParentSize().background(AppTheme.colors.selected).padding(horizontal = Spacing.lg),
                contentAlignment = if (offset.value > 0f) Alignment.CenterStart else Alignment.CenterEnd
            ) { AppText(chosen.label, style = AppTheme.type.bodyStrong) }
        }
        Box(
            Modifier
                .fillMaxWidth()
                .offset { IntOffset(offset.value.roundToInt(), 0) }
                .background(AppTheme.colors.surface)
                .onSizeChanged { width[0] = it.width.toFloat() }
        ) { content() }
    }
}
