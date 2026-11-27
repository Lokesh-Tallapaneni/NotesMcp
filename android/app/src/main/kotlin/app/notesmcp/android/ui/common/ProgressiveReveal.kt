package app.notesmcp.android.ui.common

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import app.notesmcp.android.ui.designsystem.theme.AppTheme

/** Rows shown in the first frame after the list changes. */
const val REVEAL_FIRST = 6

/** Rows added on each following frame, until the screen is full. */
const val REVEAL_STEP = 3

/** Past this many rows a screen is full; the rest are composed by the list as they scroll in. */
const val REVEAL_SCREEN = 24

/**
 * How many rows to list right now. When [key] changes (a new filter), the first rows appear at once and the rest a
 * few per frame, so no single frame composes a screenful of new rows. Reduce motion (and tests) show all at once.
 */
@Composable
fun progressiveRowLimit(key: Any): Int {
    val reduce = AppTheme.reduceMotion
    // The first composition shows everything (nothing changed yet); a later key starts limited in its own frame.
    val shown = remember { BooleanArray(1) }
    var limit by remember(key) { mutableIntStateOf(if (reduce || !shown[0]) Int.MAX_VALUE else REVEAL_FIRST) }
    LaunchedEffect(key) {
        if (limit == Int.MAX_VALUE) {
            shown[0] = true
            return@LaunchedEffect
        }
        while (limit < REVEAL_SCREEN) {
            withFrameNanos { }
            limit += REVEAL_STEP
        }
        limit = Int.MAX_VALUE
    }
    return limit
}
