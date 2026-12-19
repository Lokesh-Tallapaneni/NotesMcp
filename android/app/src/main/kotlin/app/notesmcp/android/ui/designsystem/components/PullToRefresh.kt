package app.notesmcp.android.ui.designsystem.components

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.nestedscroll.NestedScrollConnection
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import androidx.compose.ui.input.nestedscroll.nestedScroll
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.Velocity
import androidx.compose.ui.unit.dp
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import kotlin.math.roundToInt
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private val TRIGGER_DISTANCE = 72.dp
private val INDICATOR_SIZE = 24.dp
private const val RESISTANCE = 0.5f
private const val SPIN_MS = 900
private const val FULL_TURN = 360f
private const val ARC_SWEEP = 270f
private const val SETTLE_MS = 180

const val REFRESH_RING_TAG = "refresh-ring"

/**
 * Refreshes the list it is read in, for a control that does not need a pull (TalkBack, a keyboard or switch access
 * never start one); null outside a [PullToRefreshBox] and while it refreshes.
 */
val LocalRefresh = compositionLocalOf<(() -> Unit)?> { null }

/**
 * Pull down on a scrolled-to-top list to refresh it. A ring follows the finger and spins while [refreshing].
 * With reduced motion the ring does not spin or follow; the list simply shows it while loading.
 */
@Composable
fun PullToRefreshBox(
    refreshing: Boolean,
    onRefresh: () -> Unit,
    modifier: Modifier = Modifier,
    content: @Composable () -> Unit
) {
    val scope = rememberCoroutineScope()
    val trigger = with(LocalDensity.current) { TRIGGER_DISTANCE.toPx() }
    val pull = remember { Animatable(0f) }
    val reduce = AppTheme.reduceMotion
    val refreshingNow by rememberUpdatedState(refreshing)

    LaunchedEffect(refreshing) {
        pull.animateTo(if (refreshing) trigger else 0f, tween(SETTLE_MS))
    }

    val connection = remember(trigger, refreshing) {
        object : NestedScrollConnection {
            override fun onPreScroll(available: Offset, source: NestedScrollSource): Offset {
                if (refreshing || available.y >= 0f || pull.value <= 0f) return Offset.Zero
                val consumed = maxOf(available.y, -pull.value)
                scope.launch { pull.snapTo(pull.value + consumed) }
                return Offset(0f, consumed)
            }

            override fun onPostScroll(consumed: Offset, available: Offset, source: NestedScrollSource): Offset {
                if (refreshing || source != NestedScrollSource.UserInput || available.y <= 0f) return Offset.Zero
                scope.launch { pull.snapTo((pull.value + available.y * RESISTANCE).coerceAtMost(trigger * 2)) }
                return Offset(0f, available.y)
            }

            override suspend fun onPreFling(available: Velocity): Velocity {
                if (!refreshing &&
                    pull.value >= trigger
                ) {
                    onRefresh()
                    // A refresh that fails before `refreshing` ever turns on would leave the ring held open.
                    scope.launch {
                        delay(SETTLE_MS.toLong())
                        if (!refreshingNow) pull.animateTo(0f, tween(SETTLE_MS))
                    }
                } else if (!refreshing && pull.value > 0f) {
                    // Settle beside the fling, not before it: awaiting this would hold every fling for SETTLE_MS.
                    scope.launch { pull.animateTo(0f, tween(SETTLE_MS)) }
                }
                return Velocity.Zero
            }
        }
    }

    Box(modifier.nestedScroll(connection)) {
        Box(
            Modifier.offset {
                IntOffset(0, if (reduce) 0 else pull.value.roundToInt().coerceAtMost(trigger.roundToInt()))
            }
        ) {
            CompositionLocalProvider(LocalRefresh provides onRefresh.takeUnless { refreshing }, content = content)
        }
        if (pull.value > 0f || refreshing) {
            RefreshRing(
                progress = (pull.value / trigger).coerceIn(0f, 1f),
                spinning = refreshing,
                modifier = Modifier
                    .testTag(REFRESH_RING_TAG)
                    .align(Alignment.TopCenter)
                    .offset {
                        IntOffset(0, (pull.value.coerceAtMost(trigger) / 2 - INDICATOR_SIZE.toPx() / 2).roundToInt())
                    }
            )
        }
    }
}

@Composable
private fun RefreshRing(progress: Float, spinning: Boolean, modifier: Modifier) {
    val color = AppTheme.colors.ink2
    val reduce = AppTheme.reduceMotion
    val rotation = if (spinning && !reduce) {
        rememberInfiniteTransition(label = "spin").animateFloat(
            initialValue = 0f,
            targetValue = FULL_TURN,
            animationSpec = infiniteRepeatable(tween(SPIN_MS, easing = LinearEasing), RepeatMode.Restart),
            label = "spinAngle"
        ).value
    } else {
        0f
    }
    Canvas(
        modifier.size(INDICATOR_SIZE).graphicsLayer {
            rotationZ = rotation
            alpha =
                progress.coerceAtLeast(if (spinning) 1f else 0f)
        }
    ) {
        val stroke = 2.dp.toPx()
        drawArc(
            color = color,
            startAngle = -90f,
            sweepAngle = if (spinning) ARC_SWEEP else ARC_SWEEP * progress,
            useCenter = false,
            topLeft = Offset(stroke / 2, stroke / 2),
            size = Size(size.width - stroke, size.height - stroke),
            style = Stroke(stroke, cap = StrokeCap.Round)
        )
    }
}
