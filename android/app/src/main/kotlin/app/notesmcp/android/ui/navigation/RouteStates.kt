package app.notesmcp.android.ui.navigation

import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Stable
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.SaveableStateHolder
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelStore
import androidx.lifecycle.ViewModelStoreOwner
import androidx.lifecycle.viewmodel.compose.LocalViewModelStoreOwner

/**
 * Each open page's saved state (where its list was scrolled to, a filter, a chosen view, an open editor), keyed by its
 * place in the stack rather than by where it is drawn. On a wide screen a record type moves from the right pane to the
 * left when a record opens beside it, and back again ([TwoPaneLayout] moves it as one keyed page), and the record
 * never inherits it.
 * A page's state is kept while another page is open over it, and dropped once it is popped, so reopening it starts
 * fresh.
 */
@Stable
internal class RouteStates(private val holder: SaveableStateHolder, private val stores: PageStores) {
    private val depths = mutableMapOf<String, Int>()

    /** The key that names [route], the [depth]-th page of the stack (1 for the first), wherever it is drawn. */
    fun keyOf(depth: Int, route: DetailRoute): String = "detail:$depth:${route.encode()}"

    /**
     * [route], the [depth]-th page of the stack, drawn with its own saved state and its own view models; what it shares
     * with the lists (batch actions, the catalog, the queue) stays with the session ([sessionViewModels]).
     */
    @Composable
    fun Slot(depth: Int, route: DetailRoute, content: @Composable () -> Unit) {
        val key = keyOf(depth, route)
        depths[key] = depth
        val session = checkNotNull(LocalViewModelStoreOwner.current)
        holder.SaveableStateProvider(key) {
            CompositionLocalProvider(LocalSessionViewModels provides session) {
                ProvideViewModels(stores.storeFor(key), key, content)
            }
        }
    }

    /**
     * Drops the saved state and view models of pages in neither [stack] nor [waiting], the pages Back from Search
     * returns to: popped, or replaced beside a list. An item page's half a dozen view models would otherwise stay for
     * the whole sign-in.
     */
    fun keepOnly(stack: List<DetailRoute>, waiting: List<DetailRoute> = emptyList()) {
        val kept = HashSet<String>()
        listOf(stack, waiting).forEach { pages ->
            pages.mapIndexedTo(kept) { index, route -> keyOf(index + 1, route) }
        }
        depths.keys.filter { it !in kept }.forEach {
            depths.remove(it)
            holder.removeState(it)
        }
        stores.keepOnly(kept)
    }
}

/**
 * The view models of each open page, held in the session's store so a rotation keeps them, and cleared when the page
 * leaves the stack; also Quick add's, cleared when it closes so the next one starts empty.
 */
internal class PageStores : ViewModel() {
    private val stores = mutableMapOf<String, ViewModelStore>()

    fun storeFor(key: String): ViewModelStore = stores.getOrPut(key) { ViewModelStore() }

    fun clear(key: String) {
        stores.remove(key)?.clear()
    }

    /** Clears every page's store but those of [pages] (Quick add's is not a page and stays). */
    fun keepOnly(pages: Set<String>) {
        stores.keys.filter { it.startsWith(PAGE_PREFIX) && it !in pages }.forEach(::clear)
    }

    override fun onCleared() {
        stores.values.forEach(ViewModelStore::clear)
        stores.clear()
    }
}

private const val PAGE_PREFIX = "detail:"

/** The session's view-model owner, for a page's models shared with the lists; null outside a page. */
internal val LocalSessionViewModels = staticCompositionLocalOf<ViewModelStoreOwner?> { null }

/** Where a model shared between the lists and the pages lives: the session's owner, inside a page or not. */
@Composable
internal fun sessionViewModels(): ViewModelStoreOwner =
    LocalSessionViewModels.current ?: checkNotNull(LocalViewModelStoreOwner.current)

/** [RouteStates] over [holder], the screen's one saved-state holder (the top-level pages keep theirs in it too). */
@Composable
internal fun rememberRouteStates(holder: SaveableStateHolder, stores: PageStores): RouteStates =
    remember(holder, stores) { RouteStates(holder, stores) }
