package app.notesmcp.android.ui.navigation

import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.ContentTransform
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.runtime.Composable
import androidx.compose.runtime.saveable.SaveableStateHolder
import app.notesmcp.android.ui.designsystem.tokens.Motion

/** Which way a screen change moves, from how deep the stack is before and after (spec B12). */
enum class NavDirection { FORWARD, BACK, NONE }

fun navDirection(fromDepth: Int, toDepth: Int): NavDirection = when {
    toDepth > fromDepth -> NavDirection.FORWARD
    toDepth < fromDepth -> NavDirection.BACK
    else -> NavDirection.NONE
}

/** How far the outgoing screen is pushed while the back gesture is in progress, as a fraction of its width. */
const val PREDICTIVE_BACK_SHIFT = 0.12f

/** Scale of the screen at full back progress. */
const val PREDICTIVE_BACK_SCALE = 0.94f

/** The back gesture reports 0..1; anything outside that is clamped so the screen never moves past its range. */
fun backProgress(raw: Float): Float = raw.coerceIn(0f, 1f)

/** The screen underneath moves a quarter of its width while the new one slides over it. */
private const val BEHIND_SLIDE_DIVISOR = 4

/** What the animated area shows: the top-level screen (depth 0) or the detail on top of the stack. */
internal data class NavState(val depth: Int, val route: DetailRoute?)

/**
 * The top-level screens, one at a time. Each keeps its own saved state (scroll position, filters) while another is
 * shown, and the change between them is a short fade with a slight slide toward the side the new one sits on.
 */
@Composable
internal fun TopLevelHost(
    destination: Destination,
    reduced: Boolean,
    saveable: SaveableStateHolder,
    content: @Composable (Destination) -> Unit
) {
    AnimatedContent(
        targetState = destination,
        transitionSpec = { destinationTransition(initialState, targetState, reduced) },
        label = "destination"
    ) { shown ->
        saveable.SaveableStateProvider("top:${shown.name}") { content(shown) }
    }
}

/** Switching between top-level screens: fade, plus a slide of a fraction of the width along the bar's order. */
private fun destinationTransition(from: Destination, to: Destination, reduced: Boolean): ContentTransform {
    val fade = Motion.feedback<Float>(Motion.FAST)
    // The Menu's order, which a chosen bar keeps, so a switch between two tabs slides the way the bar reads.
    val bar = Destination.BAR_CHOICES
    val toward = if (from in bar && to in bar) (bar.indexOf(to) - bar.indexOf(from)).coerceIn(-1, 1) else 0
    if (reduced || toward == 0) return fadeIn(fade) togetherWith fadeOut(fade)
    val move = tween<androidx.compose.ui.unit.IntOffset>(Motion.FAST, easing = Motion.easing)
    return (slideInHorizontally(move) { toward * it / TAB_SLIDE_DIVISOR } + fadeIn(fade)) togetherWith
        (slideOutHorizontally(move) { -toward * it / TAB_SLIDE_DIVISOR } + fadeOut(fade))
}

private const val TAB_SLIDE_DIVISOR = 16

/** Forward slides in from the right, back slides out to it; with reduced motion both only fade. */
internal fun screenTransition(from: Int, to: Int, reduced: Boolean): ContentTransform {
    val fade = Motion.feedback<Float>(Motion.BASE)
    if (reduced || navDirection(from, to) == NavDirection.NONE) return fadeIn(fade) togetherWith fadeOut(fade)
    val move = tween<androidx.compose.ui.unit.IntOffset>(Motion.SLOW, easing = Motion.easing)
    return if (navDirection(from, to) == NavDirection.FORWARD) {
        (slideInHorizontally(move) { it } + fadeIn(fade)) togetherWith
            (slideOutHorizontally(move) { -it / BEHIND_SLIDE_DIVISOR } + fadeOut(fade))
    } else {
        (slideInHorizontally(move) { -it / BEHIND_SLIDE_DIVISOR } + fadeIn(fade)) togetherWith
            (slideOutHorizontally(move) { it } + fadeOut(fade))
    }
}
