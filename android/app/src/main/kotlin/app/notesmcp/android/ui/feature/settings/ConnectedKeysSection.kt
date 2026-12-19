package app.notesmcp.android.ui.feature.settings

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.model.ConnectedKey
import app.notesmcp.android.domain.model.KeyKind
import app.notesmcp.android.domain.model.KeyScope
import app.notesmcp.android.ui.common.LoadingRows
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.OnDone
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.common.rememberDialogCall
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppDialog
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.Panel
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import java.time.Duration
import java.time.Instant
import java.time.OffsetDateTime
import java.time.format.DateTimeParseException

/** The keys that can reach the server, read and revoked on the server; an admin phone only. */
class ConnectedKeysChoice(
    val load: suspend () -> AppResult<List<ConnectedKey>>,
    val revoke: suspend (String) -> AppResult<Unit>,
    /** This phone's own key: it is named, and ended with Sign out rather than revoked from here. */
    val ownPrefix: String,
    val now: () -> Instant,
    /** Why they cannot be read now (offline), shown in place of the rows; null when they can. */
    val unavailable: Int? = null,
    /** Signs out every browser, and every phone that signed in with the password. */
    val signOutBrowsers: suspend () -> AppResult<Unit> = { AppResult.Success(Unit) },
    /** Ends this phone's sign-in here, after the server ended its key. */
    val signOutHere: suspend () -> Unit = {}
)

/** A lost phone or laptop can be cut off from here, so it does not need a computer at hand. */
@Composable
internal fun ConnectedKeysSection(choice: ConnectedKeysChoice) {
    val call = rememberDialogCall<List<ConnectedKey>, Unit>("connected-keys")
    var revoking by rememberSaveable { mutableStateOf<String?>(null) }
    var revoked by rememberSaveable { mutableStateOf<String?>(null) }
    var askingBrowsers by rememberSaveable { mutableStateOf(false) }
    var browsersOut by rememberSaveable { mutableStateOf(false) }
    val available = choice.unavailable == null
    LaunchedEffect(available) { if (available) call.load(choice.load) }
    val keys = call.form
    Panel {
        Column(verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
            AppText(stringResource(R.string.settings_keys_title), style = AppTheme.type.bodyStrong)
            MutedText(stringResource(R.string.settings_keys_note))
            keys?.forEach { key ->
                val own = key.prefix == choice.ownPrefix
                val revoke: () -> Unit = { revoking = key.prefix }
                KeyRow(key, own, usedWords(key.lastUsedAt, choice.now()), revoke.takeIf { available && !own })
            }
            if (keys != null && keys.none { it.prefix != choice.ownPrefix }) {
                MutedText(stringResource(R.string.settings_keys_none))
            }
            if (keys == null && available && call.error == null) LoadingRows(rows = 2)
            choice.unavailable?.let { MutedText(stringResource(it)) }
            call.error?.takeIf { available }?.let { failed ->
                MutedText(failed.message())
                AppButton(stringResource(R.string.action_try_again), {
                    call.load(choice.load)
                }, style = ButtonStyle.QUIET)
            }
            revoked?.let { MutedText(stringResource(R.string.settings_keys_revoked, it)) }
            MutedText(stringResource(R.string.settings_browsers_note))
            if (browsersOut) MutedText(stringResource(R.string.settings_browsers_done))
            AppButton(
                stringResource(R.string.settings_browsers_sign_out),
                { askingBrowsers = true },
                style = ButtonStyle.QUIET,
                enabled = available
            )
        }
    }
    if (askingBrowsers) {
        val thisPhone = keys?.firstOrNull { it.prefix == choice.ownPrefix }?.signedInWithPassword == true
        SignOutBrowsersDialog(thisPhone, choice, close = { askingBrowsers = false }) {
            askingBrowsers = false
            browsersOut = true
        }
    }
    keys?.firstOrNull { it.prefix == revoking }?.let { key ->
        RevokeDialog(key, choice.revoke, close = { revoking = null }) {
            revoked = key.label
            revoking = null
            call.keep(keys.filterNot { it.prefix == key.prefix })
        }
    }
}

/** When a key was last used, in days: what tells a lost device from one in use. */
internal sealed interface UsedWords {
    data object Never : UsedWords

    data class DaysAgo(val days: Int) : UsedWords
}

internal fun usedWords(lastUsedAt: String?, now: Instant): UsedWords {
    val used = lastUsedAt?.let {
        try {
            OffsetDateTime.parse(it).toInstant()
        } catch (_: DateTimeParseException) {
            null
        }
    } ?: return UsedWords.Never
    return UsedWords.DaysAgo(Duration.between(used, now).toDays().coerceAtLeast(0).toInt())
}

@Composable
private fun UsedWords.text(): String = when (this) {
    UsedWords.Never -> stringResource(R.string.settings_keys_never_used)
    is UsedWords.DaysAgo -> if (days == 0) {
        stringResource(R.string.settings_keys_used_today)
    } else {
        pluralStringResource(R.plurals.settings_keys_used_days, days, days)
    }
}

@Composable
private fun KeyRow(key: ConnectedKey, own: Boolean, used: UsedWords, onRevoke: (() -> Unit)?): Unit = Row(
    verticalAlignment = Alignment.CenterVertically,
    horizontalArrangement = Arrangement.spacedBy(Spacing.md)
) {
    Column(Modifier.weight(1f)) {
        AppText(if (own) stringResource(R.string.settings_keys_this_phone) else key.label)
        val kind = when (key.kind) {
            KeyKind.AGENT -> stringResource(R.string.agents_key_ai)
            KeyKind.PERSON -> stringResource(R.string.agents_key_person)
            null -> null
        }
        val scope = stringResource(key.scope.words())
        MutedText(listOfNotNull(kind, scope, used.text()).joinToString(" · "))
    }
    if (onRevoke != null) AppButton(stringResource(R.string.settings_keys_revoke), onRevoke, style = ButtonStyle.QUIET)
}

private fun KeyScope?.words(): Int = when (this) {
    KeyScope.READ -> R.string.settings_scope_read
    KeyScope.WRITE -> R.string.settings_scope_write
    KeyScope.ADMIN -> R.string.settings_scope_admin
    null -> R.string.settings_scope_unknown
}

@Composable
private fun SignOutBrowsersDialog(
    thisPhone: Boolean,
    choice: ConnectedKeysChoice,
    close: () -> Unit,
    onDone: () -> Unit
) {
    val call = rememberDialogCall<Unit, Unit>("sign-out-browsers")
    call.OnDone { onDone() }
    AppDialog(stringResource(R.string.settings_browsers_title), close, actions = {
        AppButton(stringResource(R.string.action_cancel), close, style = ButtonStyle.QUIET)
        AppButton(
            stringResource(R.string.settings_browsers_go),
            {
                call.submit {
                    choice.signOutBrowsers().also { if (it is AppResult.Success && thisPhone) choice.signOutHere() }
                }
            },
            style = ButtonStyle.DANGER,
            loading = call.saving
        )
    }) {
        AppText(stringResource(R.string.settings_browsers_message), color = AppTheme.colors.ink2)
        if (thisPhone) AppText(stringResource(R.string.settings_browsers_this_phone), color = AppTheme.colors.ink2)
        call.error?.let { AppText(it.message(), color = AppTheme.colors.signal, style = AppTheme.type.secondary) }
    }
}

@Composable
private fun RevokeDialog(
    key: ConnectedKey,
    revoke: suspend (String) -> AppResult<Unit>,
    close: () -> Unit,
    onRevoked: () -> Unit
) {
    val call = rememberDialogCall<Unit, Unit>("revoke-key")
    call.OnDone { onRevoked() }
    AppDialog(stringResource(R.string.settings_keys_revoke_title, key.label), close, actions = {
        AppButton(stringResource(R.string.action_cancel), close, style = ButtonStyle.QUIET)
        AppButton(
            stringResource(R.string.settings_keys_revoke_go),
            { call.submit { revoke(key.prefix) } },
            style = ButtonStyle.DANGER,
            loading = call.saving
        )
    }) {
        AppText(stringResource(R.string.settings_keys_revoke_message), color = AppTheme.colors.ink2)
        call.error?.let { AppText(it.message(), color = AppTheme.colors.signal, style = AppTheme.type.secondary) }
    }
}
