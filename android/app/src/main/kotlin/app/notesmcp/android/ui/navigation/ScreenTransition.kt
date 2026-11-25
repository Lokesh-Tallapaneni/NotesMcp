package app.notesmcp.android.ui.navigation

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
