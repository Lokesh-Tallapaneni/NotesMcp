package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.ui.designsystem.components.Banner
import app.notesmcp.android.ui.designsystem.components.BannerTone
import app.notesmcp.android.ui.designsystem.components.StatusChip
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/**
 * The notices shown above every screen: offline and server trouble as a slim one-line chip, a rejected key as a
 * banner with Sign in. Online with a good key draws nothing. Wording follows spec 6 and 5.3.
 */
@Composable
fun StatusBanners(
    connection: ConnectionState,
    keyRejected: Boolean,
    onSignIn: () -> Unit,
    modifier: Modifier = Modifier
) {
    if (connection == ConnectionState.ONLINE && !keyRejected) return
    Column(
        modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.xs),
        verticalArrangement = Arrangement.spacedBy(Spacing.sm)
    ) {
        if (keyRejected) {
            Banner(
                message = stringResource(R.string.banner_key_rejected),
                tone = BannerTone.ERROR,
                actionLabel = stringResource(R.string.banner_action_sign_in),
                onAction = onSignIn
            )
        }
        when (connection) {
            ConnectionState.OFFLINE -> StatusChip(stringResource(R.string.banner_offline))
            ConnectionState.SERVER_ERROR -> StatusChip(stringResource(R.string.banner_server_error))
            ConnectionState.ONLINE -> Unit
        }
    }
}
