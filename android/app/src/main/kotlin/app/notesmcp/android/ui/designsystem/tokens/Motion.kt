package app.notesmcp.android.ui.designsystem.tokens

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.AnimationVector1D
import androidx.compose.animation.core.CubicBezierEasing
import androidx.compose.animation.core.FiniteAnimationSpec
import androidx.compose.animation.core.snap
import androidx.compose.animation.core.tween
import androidx.compose.foundation.lazy.LazyItemScope
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.ui.graphics.graphicsLayer
import app.notesmcp.android.ui.designsystem.theme.AppTheme

/**
 * Durations and the one easing curve. Frequency decides motion: typing and scrolling are not animated, a tab
 * switch gets only a short slide ([FAST], see [TabSlide]); sheets and dialogs use [BASE] or [SLOW]. No
 * interaction animation is longer than [MAX_INTERACTION].
 */
object Motion {
    const val FAST = 120
    const val BASE = 180
    const val SLOW = 200
    const val MAX_INTERACTION = 400
    const val SHIMMER_LOOP = 1400

    // The web's --ease; tests/web/test_motion_tokens.py keeps the two (and the durations) the same.
    val easing = CubicBezierEasing(0.22f, 1f, 0.36f, 1f)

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
).then(LocalTabSlide.current)

private const val SLIDE_DISTANCE_DP = 8f
private const val SLIDE_FADE = 0.45f

/** Which way a list enters when the tab changes: 1 from the right (a later tab), -1 from the left, 0 not at all. */
fun slideDirection(from: Int, to: Int): Int = (to - from).coerceIn(-1, 1)

/**
 * Rows enter from the side of the tab just chosen: a few dp and a partial fade, read in the draw phase so a
 * switch costs no recomposition. Reduced motion keeps the fade and drops the movement. Only a tab change starts
 * it, never a reload or typing in a filter, because those must not move the page.
 */
@Stable
class TabSlide internal constructor(
    private val progress: Animatable<Float, AnimationVector1D>,
    private val reduced: Boolean
) {
    val modifier: Modifier = Modifier.graphicsLayer {
        val p = progress.value
        if (!reduced) translationX = p * SLIDE_DISTANCE_DP * density
        alpha = 1f - kotlin.math.abs(p) * SLIDE_FADE
    }
}

/** The slide the rows of a list read through [rowMotion]; a screen without tabs leaves it empty. */
val LocalTabSlide = compositionLocalOf<Modifier> { Modifier }

/** A [TabSlide] that plays when [index] (the position of the chosen tab) changes, and not on first composition. */
@Composable
fun rememberTabSlide(index: Int): TabSlide {
    val reduced = AppTheme.reduceMotion
    val progress = remember { Animatable(0f) }
    var previous by remember { mutableIntStateOf(index) }
    LaunchedEffect(index) {
        val direction = slideDirection(previous, index)
        previous = index
        if (direction == 0) return@LaunchedEffect
        progress.snapTo(direction.toFloat())
        progress.animateTo(0f, tween(Motion.FAST, easing = Motion.easing))
    }
    return remember(reduced) { TabSlide(progress, reduced) }
}

private const val REVEAL_FROM = 0.4f

/** Opens from the right edge, where the search icon sits: the width grows from 40% and the content fades in, once. */
@Composable
fun Modifier.revealFromEnd(): Modifier {
    val reduced = AppTheme.reduceMotion
    val progress = remember { Animatable(if (reduced) 1f else 0f) }
    LaunchedEffect(Unit) { if (!reduced) progress.animateTo(1f, tween(Motion.BASE, easing = Motion.easing)) }
    return graphicsLayer {
        transformOrigin = TransformOrigin(1f, 0.5f)
        scaleX = REVEAL_FROM + (1f - REVEAL_FROM) * progress.value
        alpha = progress.value
    }
}
