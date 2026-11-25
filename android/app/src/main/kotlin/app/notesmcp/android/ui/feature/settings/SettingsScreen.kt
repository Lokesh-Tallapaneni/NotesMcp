package app.notesmcp.android.ui.feature.settings

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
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
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.Account
import app.notesmcp.android.domain.model.KeyScope
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppSwitch
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.Banner
import app.notesmcp.android.ui.designsystem.components.BannerTone
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ConfirmDialog
import app.notesmcp.android.ui.designsystem.components.Panel
import app.notesmcp.android.ui.designsystem.components.label
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.navigation.Destination
import app.notesmcp.android.widget.requestPinTodayWidget

@Composable
fun SettingsRoute(
    viewModel: SettingsViewModel,
    local: LocalSettingsViewModel,
    onOpenQueue: () -> Unit,
    modifier: Modifier = Modifier
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val localState by local.state.collectAsStateWithLifecycle()
    var remindersDenied by rememberSaveable { mutableStateOf(false) }
    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        remindersDenied = !granted
        if (granted) local.onEvent(LocalSettingsEvent.SetReminders(true))
    }
    val context = LocalContext.current
    val onLocal: (LocalSettingsEvent) -> Unit = { event ->
        if (event == LocalSettingsEvent.AddWidget) {
            requestPinTodayWidget(context)
        } else if (event is LocalSettingsEvent.SetReminders && event.on && !notificationsGranted(context)) {
            permission.launch(Manifest.permission.POST_NOTIFICATIONS)
        } else {
            remindersDenied = false
            local.onEvent(event)
        }
    }
    SettingsScreen(state, viewModel::onEvent, modifier, onOpenQueue, localState, onLocal, remindersDenied)
}

private fun notificationsGranted(context: Context): Boolean =
    Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU ||
        ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) ==
        PackageManager.PERMISSION_GRANTED

@Composable
fun SettingsScreen(
    state: SettingsUiState,
    onEvent: (SettingsUiEvent) -> Unit,
    modifier: Modifier = Modifier,
    onOpenQueue: () -> Unit = {},
    local: LocalSettingsUiState? = null,
    onLocal: (LocalSettingsEvent) -> Unit = {},
    remindersDenied: Boolean = false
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
            if (local != null) PhonePanel(local, onLocal, remindersDenied)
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

@Composable
private fun PhonePanel(state: LocalSettingsUiState, onEvent: (LocalSettingsEvent) -> Unit, remindersDenied: Boolean) {
    Panel {
        Column(verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
            AppText(stringResource(R.string.settings_privacy), style = AppTheme.type.bodyStrong)
            SwitchRow(
                label = stringResource(R.string.settings_lock),
                hint = stringResource(
                    if (state.lockAvailable) R.string.settings_lock_hint else R.string.settings_lock_unavailable
                ),
                checked = state.lockEnabled,
                enabled = state.lockAvailable || state.lockEnabled,
                onChange = { onEvent(LocalSettingsEvent.SetLock(it)) }
            )
            SwitchRow(
                label = stringResource(R.string.settings_reminders),
                hint = stringResource(
                    if (remindersDenied) R.string.settings_reminders_denied else R.string.settings_reminders_hint
                ),
                checked = state.remindersEnabled,
                enabled = true,
                onChange = { onEvent(LocalSettingsEvent.SetReminders(it)) }
            )
            SwitchRow(
                label = stringResource(R.string.settings_wallpaper),
                hint = stringResource(
                    if (state.wallpaperAvailable) R.string.settings_wallpaper_hint else R.string.settings_wallpaper_old
                ),
                checked = state.wallpaperColors && state.wallpaperAvailable,
                enabled = state.wallpaperAvailable,
                onChange = { onEvent(LocalSettingsEvent.SetWallpaperColors(it)) }
            )
            AppButton(
                stringResource(R.string.settings_add_widget),
                { onEvent(LocalSettingsEvent.AddWidget) },
                Modifier.fillMaxWidth(),
                style = ButtonStyle.QUIET,
                fillWidth = true
            )
            AppText(stringResource(R.string.settings_swipe), style = AppTheme.type.bodyStrong)
            AppText(
                stringResource(R.string.settings_swipe_hint),
                style = AppTheme.type.secondary,
                color = AppTheme.colors.ink3
            )
            AppButton(
                stringResource(R.string.settings_swipe_right, state.swipeStart.label()),
                { onEvent(LocalSettingsEvent.CycleSwipeStart) },
                Modifier.fillMaxWidth(),
                style = ButtonStyle.QUIET,
                fillWidth = true
            )
            AppButton(
                stringResource(R.string.settings_swipe_left, state.swipeEnd.label()),
                { onEvent(LocalSettingsEvent.CycleSwipeEnd) },
                Modifier.fillMaxWidth(),
                style = ButtonStyle.QUIET,
                fillWidth = true
            )
            AppText(stringResource(R.string.settings_phone_bar), style = AppTheme.type.bodyStrong)
            AppButton(
                stringResource(
                    R.string.settings_phone_third,
                    stringResource(Destination.thirdTabOf(state.phoneThird).label)
                ),
                { onEvent(LocalSettingsEvent.CyclePhoneThirdTab) },
                Modifier.fillMaxWidth(),
                style = ButtonStyle.QUIET,
                fillWidth = true
            )
        }
    }
}

@Composable
private fun SwitchRow(label: String, hint: String, checked: Boolean, enabled: Boolean, onChange: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f).padding(end = Spacing.md), verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
            AppText(label)
            AppText(hint, style = AppTheme.type.secondary, color = AppTheme.colors.ink3)
        }
        AppSwitch(checked, onChange, enabled = enabled, label = label)
    }
}
