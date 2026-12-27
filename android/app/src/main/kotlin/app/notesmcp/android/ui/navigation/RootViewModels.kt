package app.notesmcp.android.ui.navigation

import android.os.Bundle
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalSavedStateRegistryOwner
import androidx.lifecycle.HasDefaultViewModelProviderFactory
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleRegistry
import androidx.lifecycle.SAVED_STATE_REGISTRY_OWNER_KEY
import androidx.lifecycle.VIEW_MODEL_STORE_OWNER_KEY
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.ViewModelStore
import androidx.lifecycle.ViewModelStoreOwner
import androidx.lifecycle.enableSavedStateHandles
import androidx.lifecycle.viewmodel.CreationExtras
import androidx.lifecycle.viewmodel.MutableCreationExtras
import androidx.lifecycle.viewmodel.compose.LocalViewModelStoreOwner
import androidx.savedstate.SavedStateRegistry
import androidx.savedstate.SavedStateRegistryController
import androidx.savedstate.SavedStateRegistryOwner

/**
 * What the root shows for [account]: its signed-in app, or Connect (first sign-in, or again for a rejected key).
 * [Shell.scope] names the key it is signed in with.
 */
sealed interface RootView {
    val account: String

    data class Shell(override val account: String, val scope: String) : RootView

    data class Connect(override val account: String, val signedIn: Boolean) : RootView
}

/**
 * The view models of each account's signed-in screens, and of Connect. Switching accounts keeps the screens left
 * behind, so what was being written there finishes and typed text is there on return; signing out, or signing in
 * with another key, ends that account's screens. A successful connect forgets the typed key. Lives in the activity's
 * store, so a rotation keeps everything.
 */
class RootStores : ViewModel() {
    private class Session(val scope: String) {
        val store = ViewModelStore()
    }

    private val sessions = mutableMapOf<String, Session>()
    private var connect = ViewModelStore()
    private var connectShown = false

    fun storeFor(view: RootView): ViewModelStore = when (view) {
        is RootView.Shell -> {
            if (connectShown) {
                connect = renewed(connect)
                connectShown = false
            }
            if (sessions[view.account]?.scope != view.scope) end(view.account)
            sessions.getOrPut(view.account) { Session(view.scope) }.store
        }
        is RootView.Connect -> {
            if (!view.signedIn) end(view.account)
            connectShown = true
            connect
        }
    }

    /** Ends the screens of accounts that left the phone: all that are not among [accounts]. */
    fun keepOnly(accounts: Set<String>) = (sessions.keys - accounts).forEach(::end)

    private fun end(account: String) {
        sessions.remove(account)?.store?.clear()
    }

    private fun renewed(old: ViewModelStore): ViewModelStore = ViewModelStore().also { old.clear() }

    override fun onCleared() {
        sessions.values.forEach { it.store.clear() }
        connect.clear()
    }
}

/**
 * Makes [store] the view-model owner of [content], with saved state of its own nested under [stateKey] in the
 * activity's, so a view model's SavedStateHandle survives process death and is dropped with its store.
 */
@Composable
fun ProvideViewModels(store: ViewModelStore, stateKey: String, content: @Composable () -> Unit) {
    val parentRegistry = LocalSavedStateRegistryOwner.current.savedStateRegistry
    val parentOwner = LocalViewModelStoreOwner.current
    val owner = remember(store, parentRegistry) {
        StoreOwner(store, parentOwner as? HasDefaultViewModelProviderFactory, parentRegistry.restoredState(stateKey))
    }
    DisposableEffect(owner, parentRegistry) {
        parentRegistry.registerSavedStateProvider(stateKey, owner::saveState)
        onDispose { parentRegistry.unregisterSavedStateProvider(stateKey) }
    }
    CompositionLocalProvider(LocalViewModelStoreOwner provides owner, content = content)
}

private fun SavedStateRegistry.restoredState(key: String): Bundle? =
    if (isRestored) consumeRestoredStateForKey(key) else null

private class StoreOwner(
    override val viewModelStore: ViewModelStore,
    private val parent: HasDefaultViewModelProviderFactory?,
    restored: Bundle?
) : ViewModelStoreOwner,
    SavedStateRegistryOwner,
    HasDefaultViewModelProviderFactory {
    private val lifecycleRegistry = LifecycleRegistry(this)
    private val controller = SavedStateRegistryController.create(this)

    override val lifecycle: Lifecycle get() = lifecycleRegistry
    override val savedStateRegistry: SavedStateRegistry get() = controller.savedStateRegistry

    override val defaultViewModelProviderFactory: ViewModelProvider.Factory
        get() = parent?.defaultViewModelProviderFactory ?: ViewModelProvider.NewInstanceFactory()

    override val defaultViewModelCreationExtras: CreationExtras
        get() = MutableCreationExtras(parent?.defaultViewModelCreationExtras ?: CreationExtras.Empty).apply {
            set(SAVED_STATE_REGISTRY_OWNER_KEY, this@StoreOwner)
            set(VIEW_MODEL_STORE_OWNER_KEY, this@StoreOwner)
        }

    init {
        controller.performAttach()
        controller.performRestore(restored)
        enableSavedStateHandles()
        lifecycleRegistry.currentState = Lifecycle.State.CREATED
    }

    fun saveState(): Bundle = Bundle().also(controller::performSave)
}
