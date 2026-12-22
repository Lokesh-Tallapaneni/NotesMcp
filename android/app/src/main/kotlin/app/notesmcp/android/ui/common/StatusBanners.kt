package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.core.connectivity.ApiMismatch
import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.ui.designsystem.components.Banner
import app.notesmcp.android.ui.designsystem.components.BannerTone
import app.notesmcp.android.ui.designsystem.components.StatusChip
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** A rejected key, shown above every screen as a banner with Sign in; a good key draws nothing. Spec 5.3. */
@Composable
fun StatusBanners(keyRejected: Boolean, onSignIn: () -> Unit, modifier: Modifier = Modifier) {
    if (!keyRejected) return
    Banner(
        message = stringResource(R.string.banner_key_rejected),
        tone = BannerTone.ERROR,
        actionLabel = stringResource(R.string.banner_action_sign_in),
        onAction = onSignIn,
        modifier = modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.xs)
    )
}

/**
 * Offline, server trouble or an app and server out of step, as a slim one-line chip that floats in the bottom band
 * lists keep free for the + button, so it never pushes the page title or covers a row. Online and in step draws
 * nothing. Spec 6.
 */
@Composable
fun ConnectionChip(connection: ConnectionState, modifier: Modifier = Modifier, mismatch: ApiMismatch? = null) {
    when (connection) {
        ConnectionState.OFFLINE -> StatusChip(stringResource(R.string.banner_offline), modifier)
        ConnectionState.SERVER_ERROR -> StatusChip(stringResource(R.string.banner_server_error), modifier)
        ConnectionState.ONLINE -> when (mismatch) {
            ApiMismatch.APP_IS_OLDER -> StatusChip(stringResource(R.string.chip_update_app), modifier)
            ApiMismatch.SERVER_IS_OLDER -> StatusChip(stringResource(R.string.chip_update_server), modifier)
            null -> Unit
        }
    }
}

/** Whether [ConnectionChip] draws anything, so lists keep room for it. */
fun connectionChipShown(connection: ConnectionState, mismatch: ApiMismatch?): Boolean =
    connection != ConnectionState.ONLINE || mismatch != null
