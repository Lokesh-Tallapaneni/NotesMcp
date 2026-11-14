package app.notesmcp.android.ui.navigation

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.domain.model.NavCounts
import app.notesmcp.android.ui.common.StatusBanners
import app.notesmcp.android.ui.common.WindowSize
import app.notesmcp.android.ui.common.currentWindowSize
import app.notesmcp.android.ui.designsystem.components.BottomNavBar
import app.notesmcp.android.ui.designsystem.components.NavEntry
import app.notesmcp.android.ui.designsystem.components.NavRail
import app.notesmcp.android.ui.designsystem.components.Sidebar
import app.notesmcp.android.ui.designsystem.theme.AppTheme

/** What the shell needs to draw; the stateful wrapper fills it from the app's state. */
data class ShellState(
    val destination: Destination,
    val counts: NavCounts?,
    val connection: ConnectionState,
    val keyRejected: Boolean
)

/**
 * The frame around every top-level screen: a bottom bar on phones, a rail from 600 dp, a sidebar from 840 dp,
 * and the status banners above the content. Stateless; previews call it directly.
 */
@Composable
fun AppShell(
    state: ShellState,
    onSelect: (Destination) -> Unit,
    onSignIn: () -> Unit,
    modifier: Modifier = Modifier,
    windowSize: WindowSize = currentWindowSize(),
    content: @Composable () -> Unit
) {
    val entries = navEntries(state.counts)
    val onKey: (String) -> Unit = { onSelect(Destination.fromKey(it)) }
    val body: @Composable () -> Unit = {
        Column(Modifier.fillMaxSize().statusBarsPadding()) {
            StatusBanners(state.connection, state.keyRejected, onSignIn)
            Box(Modifier.fillMaxSize()) { content() }
        }
    }
    Box(modifier.fillMaxSize().background(AppTheme.colors.bg)) {
        when (windowSize) {
            WindowSize.COMPACT -> Column(Modifier.fillMaxSize()) {
                Box(Modifier.weight(1f)) { body() }
                BottomNavBar(entries, state.destination.name, onKey)
            }
            WindowSize.MEDIUM -> Row(Modifier.fillMaxSize()) {
                NavRail(entries, state.destination.name, onKey)
                Box(Modifier.weight(1f)) { body() }
            }
            WindowSize.EXPANDED -> Row(Modifier.fillMaxSize()) {
                Sidebar(stringResource(R.string.app_name), entries, state.destination.name, onKey)
                Box(Modifier.weight(1f)) { body() }
            }
        }
    }
}

@Composable
private fun navEntries(counts: NavCounts?): List<NavEntry> = Destination.entries.map { destination ->
    val count = when (destination) {
        Destination.TODAY -> counts?.today ?: 0
        Destination.TASKS -> counts?.tasks ?: 0
        Destination.SETTINGS -> 0
    }
    NavEntry(destination.name, stringResource(destination.label), destination.icon, count)
}
