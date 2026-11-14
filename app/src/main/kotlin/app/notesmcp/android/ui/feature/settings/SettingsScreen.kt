package app.notesmcp.android.ui.feature.settings

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.Account
import app.notesmcp.android.domain.model.KeyScope
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.Banner
import app.notesmcp.android.ui.designsystem.components.BannerTone
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ConfirmDialog
import app.notesmcp.android.ui.designsystem.components.Panel
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

@Composable
fun SettingsRoute(viewModel: SettingsViewModel, onOpenQueue: () -> Unit, modifier: Modifier = Modifier) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    SettingsScreen(state, viewModel::onEvent, modifier, onOpenQueue)
}

@Composable
fun SettingsScreen(
    state: SettingsUiState,
    onEvent: (SettingsUiEvent) -> Unit,
    modifier: Modifier = Modifier,
    onOpenQueue: () -> Unit = {}
) {
    Box(modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        Column(
            Modifier
                .widthIn(max = Sizes.contentMaxWidth)
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .padding(Spacing.lg),
            verticalArrangement = Arrangement.spacedBy(Spacing.lg)
        ) {
            AppText(stringResource(R.string.settings_title), style = AppTheme.type.pageTitleCompact)
            state.account?.let { AccountPanel(it) }
            if (state.account?.treatedAsAgent == true) {
                Banner(stringResource(R.string.settings_agent_notice), tone = BannerTone.WARNING)
            }
            state.timezoneMismatch?.let {
                Banner(stringResource(R.string.settings_timezone_notice, it.server, it.device))
            }
            AppButton(stringResource(R.string.queue_open, state.pendingCount), onOpenQueue)
            if (state.account?.canWrite == false) {
                Banner(stringResource(R.string.quick_add_view_only))
            }
            AppButton(
                label = stringResource(R.string.settings_sign_out),
                onClick = { onEvent(SettingsUiEvent.AskSignOut) },
                style = ButtonStyle.DANGER
            )
        }
    }
    if (state.confirmingSignOut) {
        ConfirmDialog(
            title = stringResource(R.string.settings_sign_out_title),
            message = stringResource(R.string.settings_sign_out_body) +
                if (state.pendingCount >
                    0
                ) {
                    " " + stringResource(R.string.settings_sign_out_pending, state.pendingCount)
                } else {
                    ""
                },
            confirmLabel = stringResource(R.string.settings_sign_out_confirm),
            cancelLabel = stringResource(R.string.action_cancel),
            onConfirm = { onEvent(SettingsUiEvent.ConfirmSignOut) },
            onDismiss = { onEvent(SettingsUiEvent.DismissSignOut) },
            danger = true
        )
    }
}

@Composable
private fun AccountPanel(account: Account) {
    Panel {
        Column(verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
            AppText(stringResource(R.string.settings_connected_to, account.serverUrl), style = AppTheme.type.bodyStrong)
            Row(horizontalArrangement = Arrangement.spacedBy(Spacing.md), modifier = Modifier.fillMaxWidth()) {
                AppText(
                    stringResource(R.string.settings_key_prefix, account.prefix),
                    style = AppTheme.type.mono,
                    color = AppTheme.colors.ink2
                )
                AppText(
                    stringResource(R.string.settings_scope, stringResource(account.scope.label())),
                    color = AppTheme.colors.ink2
                )
            }
        }
    }
}

private fun KeyScope?.label(): Int = when (this) {
    KeyScope.READ -> R.string.settings_scope_read
    KeyScope.WRITE -> R.string.settings_scope_write
    KeyScope.ADMIN -> R.string.settings_scope_admin
    null -> R.string.settings_scope_unknown
}
