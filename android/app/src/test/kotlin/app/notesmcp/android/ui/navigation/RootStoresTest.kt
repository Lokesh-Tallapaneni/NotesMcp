package app.notesmcp.android.ui.navigation

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.ViewModelStore
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotSame
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

class RootStoresTest {
    private class Probe : ViewModel() {
        var cleared = false

        init {
            addCloseable { cleared = true }
        }
    }

    private fun probeIn(store: ViewModelStore): Probe = ViewModelProvider(
        store,
        object : ViewModelProvider.Factory {
            @Suppress("UNCHECKED_CAST")
            override fun <T : ViewModel> create(modelClass: Class<T>): T = Probe() as T
        }
    )[Probe::class.java]

    @Test
    fun `signing out ends every screen of the session`() {
        val stores = RootStores()
        val tasks = probeIn(stores.storeFor(RootView.Shell("a", "srv:abc")))
        val connect = stores.storeFor(RootView.Connect("a", signedIn = false))
        assertTrue(tasks.cleared)
        assertFalse(probeIn(stores.storeFor(RootView.Shell("a", "srv:abc"))) === tasks)
        assertNotSame(connect, stores.storeFor(RootView.Connect("a", signedIn = false)))
    }

    @Test
    fun `connecting ends the connect form, so a typed key does not come back after sign out`() {
        val stores = RootStores()
        val form = probeIn(stores.storeFor(RootView.Connect("a", signedIn = false)))
        stores.storeFor(RootView.Shell("a", "srv:abc"))
        assertTrue(form.cleared)
        assertFalse(probeIn(stores.storeFor(RootView.Connect("a", signedIn = false))) === form)
    }

    @Test
    fun `asking for the same side again keeps its view models`() {
        val stores = RootStores()
        val store = stores.storeFor(RootView.Shell("a", "srv:abc"))
        val tasks = probeIn(store)
        assertSame(store, stores.storeFor(RootView.Shell("a", "srv:abc")))
        assertFalse(tasks.cleared)
    }

    @Test
    fun `signing in again with the key rejected keeps the screens until the new key is in`() {
        val stores = RootStores()
        val tasks = probeIn(stores.storeFor(RootView.Shell("a", "srv:abc")))
        stores.storeFor(RootView.Connect("a", signedIn = true))
        assertFalse(tasks.cleared)
        stores.storeFor(RootView.Shell("a", "srv:abc"))
        assertFalse(tasks.cleared)
    }

    @Test
    fun `another key of the account starts with fresh screens`() {
        val stores = RootStores()
        val tasks = probeIn(stores.storeFor(RootView.Shell("a", "srv:abc")))
        stores.storeFor(RootView.Connect("a", signedIn = true))
        stores.storeFor(RootView.Shell("a", "srv:xyz"))
        assertTrue(tasks.cleared)
    }

    @Test
    fun `switching accounts keeps the screens left behind, so writes finish and typed text is there on return`() {
        val stores = RootStores()
        val first = probeIn(stores.storeFor(RootView.Shell("a", "srv:abc")))
        val second = probeIn(stores.storeFor(RootView.Shell("b", "srv:xyz")))
        assertFalse(first.cleared)
        assertSame(first, probeIn(stores.storeFor(RootView.Shell("a", "srv:abc"))))
        assertFalse(second.cleared)
    }

    @Test
    fun `an account that left the phone ends its screens and no other's`() {
        val stores = RootStores()
        val first = probeIn(stores.storeFor(RootView.Shell("a", "srv:abc")))
        val second = probeIn(stores.storeFor(RootView.Shell("b", "srv:xyz")))
        stores.keepOnly(setOf("b"))
        assertTrue(first.cleared)
        assertFalse(second.cleared)
    }

    @Test
    fun `connecting another account keeps the first one's screens`() {
        val stores = RootStores()
        val first = probeIn(stores.storeFor(RootView.Shell("a", "srv:abc")))
        stores.storeFor(RootView.Connect("b", signedIn = false))
        assertFalse(first.cleared)
    }

    @Test
    fun `leaving the activity for good ends both sides`() {
        val stores = RootStores()
        val tasks = probeIn(stores.storeFor(RootView.Shell("a", "srv:abc")))
        ViewModelStore().also { holder ->
            ViewModelProvider(
                holder,
                object : ViewModelProvider.Factory {
                    @Suppress("UNCHECKED_CAST")
                    override fun <T : ViewModel> create(modelClass: Class<T>): T = stores as T
                }
            )[RootStores::class.java]
        }.clear()
        assertTrue(tasks.cleared)
    }
}
