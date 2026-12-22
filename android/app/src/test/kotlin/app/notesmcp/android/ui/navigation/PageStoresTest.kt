package app.notesmcp.android.ui.navigation

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.ViewModelStore
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotSame
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

/** A page's view models live as long as the page is in the stack, not for the whole sign-in. */
class PageStoresTest {
    private class Probe : ViewModel() {
        var cleared = false

        override fun onCleared() {
            cleared = true
        }
    }

    private val stores = PageStores()

    private fun probeIn(store: ViewModelStore): Probe =
        ViewModelProvider(store, viewModelFactory { initializer { Probe() } })[Probe::class.java]

    @Test
    fun `a page that left the stack has its view models cleared, the pages still open keep theirs`() {
        val list = probeIn(stores.storeFor("detail:1:project:p1"))
        val popped = probeIn(stores.storeFor("detail:2:item:a"))
        val quickAdd = probeIn(stores.storeFor("quick-add"))
        stores.keepOnly(setOf("detail:1:project:p1"))
        assertTrue(popped.cleared)
        assertFalse(list.cleared)
        assertFalse(quickAdd.cleared)
        assertSame(list, probeIn(stores.storeFor("detail:1:project:p1")))
    }

    @Test
    fun `a page replaced at the same depth beside a list is cleared`() {
        val first = probeIn(stores.storeFor("detail:1:item:a"))
        stores.keepOnly(setOf("detail:1:item:b"))
        assertTrue(first.cleared)
    }

    @Test
    fun `closing quick add clears its view model and the next one starts fresh`() {
        val first = probeIn(stores.storeFor("quick-add"))
        stores.clear("quick-add")
        assertTrue(first.cleared)
        assertNotSame(first, probeIn(stores.storeFor("quick-add")))
    }
}
