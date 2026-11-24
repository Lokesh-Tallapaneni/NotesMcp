package app.notesmcp.android.ui.designsystem.tokens

import androidx.compose.animation.core.CubicBezierEasing
import androidx.compose.animation.core.FiniteAnimationSpec
import androidx.compose.animation.core.snap
import androidx.compose.animation.core.tween
import androidx.compose.foundation.lazy.LazyItemScope
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import app.notesmcp.android.ui.designsystem.theme.AppTheme

/**
 * Durations and the one easing curve. Frequency decides motion: tab switches, typing and scrolling are not
 * animated; sheets and dialogs use [BASE] or [SLOW]. No interaction animation is longer than [MAX_INTERACTION].
 */
object Motion {
    const val FAST = 120
    const val BASE = 180
    const val SLOW = 240
    const val MAX_INTERACTION = 400
    const val SHIMMER_LOOP = 1400
    val easing = CubicBezierEasing(0.2f, 0.8f, 0.2f, 1f)

    /** Colour and opacity changes are feedback, not decoration, so they stay when animations are removed. */
    fun <T> feedback(millis: Int = FAST): FiniteAnimationSpec<T> = tween(millis, easing = easing)

    /** Movement and scaling: skipped (snaps) when the system asks for reduced motion. */
    fun <T> movement(millis: Int = BASE, reduced: Boolean): FiniteAnimationSpec<T> =
        if (reduced) snap() else tween(millis, easing = easing)
}

/**
 * Rows fade in, fade out and slide to their new place when a list changes (a task completed, snoozed or added).
 * With reduced motion they only fade: opacity is feedback, movement is not.
 */
@Composable
fun LazyItemScope.rowMotion(): Modifier = Modifier.animateItem(
    fadeInSpec = Motion.feedback(Motion.BASE),
    placementSpec = if (AppTheme.reduceMotion) null else Motion.movement(Motion.BASE, reduced = false),
    fadeOutSpec = Motion.feedback(Motion.FAST)
)
