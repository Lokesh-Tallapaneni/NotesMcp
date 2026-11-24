package app.notesmcp.android.ui.lock

import androidx.compose.runtime.Composable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder

private const val APP_STATE_KEY = "app"

/**
 * Shows [lockScreen] while [locked] and [app] otherwise. The app's remembered state (the screen it was on, scroll
 * positions) is saved while the lock is showing and restored on unlock, so unlocking returns to where the user was
 * instead of starting again at Today.
 */
@Composable
fun LockGate(locked: Boolean, lockScreen: @Composable () -> Unit, app: @Composable () -> Unit) {
    val holder = rememberSaveableStateHolder()
    if (locked) lockScreen() else holder.SaveableStateProvider(APP_STATE_KEY) { app() }
}
