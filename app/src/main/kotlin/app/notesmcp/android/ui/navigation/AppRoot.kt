package app.notesmcp.android.ui.navigation

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import app.notesmcp.android.di.AppContainer
import app.notesmcp.android.di.connectFactory
import app.notesmcp.android.di.settingsFactory
import app.notesmcp.android.di.tasksFactory
import app.notesmcp.android.di.todayFactory
import app.notesmcp.android.domain.model.Account
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.connect.ConnectRoute
import app.notesmcp.android.ui.feature.connect.ConnectViewModel
import app.notesmcp.android.ui.feature.settings.SettingsRoute
import app.notesmcp.android.ui.feature.settings.SettingsViewModel
import app.notesmcp.android.ui.feature.tasks.TasksRoute
import app.notesmcp.android.ui.feature.tasks.TasksViewModel
import app.notesmcp.android.ui.feature.today.TodayRoute
import app.notesmcp.android.ui.feature.today.TodayViewModel

/**
 * Chooses between a blank frame (key store still opening), Connect (signed out, or the key was rejected and the
 * user chose to sign in again) and the app shell with its three screens.
 */
@Composable
fun AppRoot(container: AppContainer, modifier: Modifier = Modifier) {
    val ready by container.ready.collectAsStateWithLifecycle()
    if (!ready) {
        Box(modifier.fillMaxSize().background(AppTheme.colors.bg))
        return
    }
    val account by container.sessionRepository.account.collectAsStateWithLifecycle()
    val keyRejected by container.sessionRepository.keyRejected.collectAsStateWithLifecycle()
    var signingInAgain by rememberSaveable { mutableStateOf(false) }
    LaunchedEffect(keyRejected) { if (!keyRejected) signingInAgain = false }

    val current = account
    if (current == null || signingInAgain) {
        val connect: ConnectViewModel = viewModel(
            key = "connect:${current?.serverUrl}",
            factory = container.connectFactory(current?.serverUrl.orEmpty())
        )
        ConnectRoute(connect, modifier)
    } else {
        Shell(container, current, keyRejected, onSignIn = { signingInAgain = true }, modifier)
    }
}

@Composable
private fun Shell(
    container: AppContainer,
    account: Account,
    keyRejected: Boolean,
    onSignIn: () -> Unit,
    modifier: Modifier
) {
    var destination by rememberSaveable { mutableStateOf(Destination.TODAY) }
    val counts by container.countsRepository.observe().collectAsStateWithLifecycle(initialValue = null)
    val connection by container.connectivityMonitor.state.collectAsStateWithLifecycle()
    val scope = "${account.serverUrl}:${account.prefix}"
    AppShell(
        state = ShellState(destination, counts, connection, keyRejected),
        onSelect = { destination = it },
        onSignIn = onSignIn,
        modifier = modifier
    ) {
        when (destination) {
            Destination.TODAY -> {
                val vm: TodayViewModel = viewModel(key = "today:$scope", factory = container.todayFactory())
                TodayRoute(vm)
            }
            Destination.TASKS -> {
                val vm: TasksViewModel = viewModel(key = "tasks:$scope", factory = container.tasksFactory())
                TasksRoute(vm)
            }
            Destination.SETTINGS -> {
                val vm: SettingsViewModel = viewModel(key = "settings:$scope", factory = container.settingsFactory())
                SettingsRoute(vm)
            }
        }
    }
}
