package app.notesmcp.android.ui.feature.settings

import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppDialog
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.SwitchRow
import app.notesmcp.android.ui.designsystem.components.ValueRow

private const val MAX_ACCOUNT_NAME = 40

/** One of several accounts on this phone: what it is called here (on no server) and whether it may notify. */
class ThisAccount(val name: String, val muted: Boolean, val rename: (String) -> Unit, val setMuted: (Boolean) -> Unit)

@Composable
internal fun ThisAccountSection(account: ThisAccount) {
    var renaming by rememberSaveable { mutableStateOf(false) }
    SettingsSection(stringResource(R.string.settings_this_account)) {
        ValueRow(stringResource(R.string.settings_account_name), { renaming = true }, value = account.name)
        SwitchRow(
            label = stringResource(R.string.settings_account_notify),
            hint = stringResource(R.string.settings_account_notify_hint),
            checked = !account.muted,
            enabled = true,
            onCheckedChange = { account.setMuted(!it) }
        )
    }
    if (renaming) AccountNameDialog(account) { renaming = false }
}

@Composable
private fun AccountNameDialog(account: ThisAccount, close: () -> Unit) {
    var text by rememberSaveable { mutableStateOf(account.name) }
    val length = text.trim().length
    val tooLong = length > MAX_ACCOUNT_NAME
    AppDialog(stringResource(R.string.settings_account_name), close, actions = {
        AppButton(stringResource(R.string.action_cancel), close, style = ButtonStyle.QUIET)
        AppButton(stringResource(R.string.action_save), {
            account.rename(text)
            close()
        }, style = ButtonStyle.PRIMARY, enabled = !tooLong && text.trim() != account.name)
    }) {
        MutedText(stringResource(R.string.settings_account_name_hint))
        AppTextField(
            text,
            { text = it },
            label = stringResource(R.string.settings_account_name),
            error = stringResource(R.string.name_too_long, MAX_ACCOUNT_NAME, length).takeIf { tooLong }
        )
    }
}
