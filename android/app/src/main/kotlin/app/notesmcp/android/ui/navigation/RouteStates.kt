package app.notesmcp.android.ui.navigation

import androidx.compose.runtime.Composable
import androidx.compose.runtime.Stable
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.SaveableStateHolder

/**
 * Each open page's saved state (where its list was scrolled to, a filter, a chosen view, an open editor), keyed by its
 * place in the stack rather than by where it is drawn. On a wide screen a record type moves from the right pane to the
 * left when a record opens beside it, and back again ([TwoPaneLayout] moves it as one keyed page), and the record
 * never inherits it.
 * A page's state is kept while another page is open over it, and dropped once it is popped, so reopening it starts
 * fresh.
 */
@Stable
internal class RouteStates(private val holder: SaveableStateHolder) {
    private val depths = mutableMapOf<String, Int>()

    /** The key that names [route], the [depth]-th page of the stack (1 for the first), wherever it is drawn. */
    fun keyOf(depth: Int, route: DetailRoute): String = "detail:$depth:${route.encode()}"

    /** [route], the [depth]-th page of the stack, drawn with its own saved state. */
    @Composable
    fun Slot(depth: Int, route: DetailRoute, content: @Composable () -> Unit) {
        val key = keyOf(depth, route)
        depths[key] = depth
        holder.SaveableStateProvider(key, content)
    }

    /** Drops the saved state of pages deeper than [stackSize], which have been popped. */
    fun dropDeeperThan(stackSize: Int) {
        depths.filterValues { it > stackSize }.keys.toList().forEach {
            depths.remove(it)
            holder.removeState(it)
        }
    }
}

/** [RouteStates] over [holder], the screen's one saved-state holder (the top-level pages keep theirs in it too). */
@Composable
internal fun rememberRouteStates(holder: SaveableStateHolder): RouteStates = remember(holder) { RouteStates(holder) }
