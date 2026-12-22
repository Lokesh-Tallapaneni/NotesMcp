package app.notesmcp.android.ui.feature.settings

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.KeyboardType
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.model.ConversationLimits
import app.notesmcp.android.ui.common.FieldRow
import app.notesmcp.android.ui.common.LoadingRows
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.OnDone
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.common.rememberDialogCall
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppDialog
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.Panel
import app.notesmcp.android.ui.designsystem.components.ValueRow
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** How many conversations an agent runs at once and when an idle one stops; read and saved on the server. */
class AgentLimitsChoice(
    val load: suspend () -> AppResult<ConversationLimits>,
    val save: suspend (ConversationLimits) -> AppResult<ConversationLimits>,
    /** Why they cannot be read or changed now (offline), shown in place of the rows; null when they can. */
    val unavailable: Int? = null
)

/** Agent conversations: the two limits, each a row that opens one dialog to change both. */
@Composable
internal fun AgentLimitsSection(choice: AgentLimitsChoice) {
    // Read once per visit to Settings, not on every recomposition, and kept across a rotation.
    val call = rememberDialogCall<ConversationLimits, Unit>("agent-limits")
    var editing by rememberSaveable { mutableStateOf(false) }
    var saved by rememberSaveable { mutableStateOf(false) }
    val available = choice.unavailable == null
    LaunchedEffect(available) { if (available) call.load(choice.load) }
    val limits = call.form
    Panel {
        Column(verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
            AppText(stringResource(R.string.settings_agents_title), style = AppTheme.type.bodyStrong)
            AppText(
                stringResource(R.string.settings_agents_note),
                style = AppTheme.type.secondary,
                color = AppTheme.colors.ink3
            )
            when {
                limits != null && available -> {
                    ValueRow(stringResource(R.string.settings_agents_at_once), {
                        editing = true
                    }, value = "${limits.atOnce}")
                    ValueRow(stringResource(R.string.settings_agents_idle), {
                        editing = true
                    }, value = "${limits.idleMinutes}")
                }
                limits != null -> {
                    // Read-only while they cannot be changed: information, not a control.
                    FieldRow(stringResource(R.string.settings_agents_at_once), "${limits.atOnce}")
                    FieldRow(stringResource(R.string.settings_agents_idle), "${limits.idleMinutes}")
                }
                available && call.error == null -> LoadingRows(rows = 2)
            }
            choice.unavailable?.let { MutedText(stringResource(it)) }
            call.error?.takeIf { available }?.let { failed ->
                MutedText(failed.message())
                AppButton(stringResource(R.string.action_try_again), {
                    call.load(choice.load)
                }, style = ButtonStyle.QUIET)
            }
            if (saved && limits != null) {
                MutedText(stringResource(R.string.settings_agents_saved, limits.atOnce, limits.idleMinutes))
            }
        }
    }
    if (editing && limits != null && available) {
        AgentLimitsDialog(limits, choice.save, close = { editing = false }) { done ->
            call.keep(done)
            saved = true
            editing = false
        }
    }
}

@Composable
private fun AgentLimitsDialog(
    now: ConversationLimits,
    save: suspend (ConversationLimits) -> AppResult<ConversationLimits>,
    close: () -> Unit,
    onSaved: (ConversationLimits) -> Unit
) {
    var atOnce by rememberSaveable { mutableStateOf(now.atOnce.toString()) }
    var idle by rememberSaveable { mutableStateOf(now.idleMinutes.toString()) }
    val call = rememberDialogCall<Unit, ConversationLimits>("agent-limits-save")
    call.OnDone(onSaved)
    val atOnceValue = atOnce.toIntOrNull()?.takeIf { it in AT_ONCE }
    val idleValue = idle.toIntOrNull()?.takeIf { it in IDLE }
    val numbers = KeyboardOptions(keyboardType = KeyboardType.Number)
    AppDialog(stringResource(R.string.settings_agents_title), close, actions = {
        AppButton(stringResource(R.string.action_cancel), close, style = ButtonStyle.QUIET)
        AppButton(stringResource(R.string.action_save), {
            if (atOnceValue != null && idleValue != null) {
                val limits = ConversationLimits(idleValue, atOnceValue)
                call.submit { save(limits) }
            }
        }, style = ButtonStyle.PRIMARY, enabled = atOnceValue != null && idleValue != null, loading = call.saving)
    }) {
        AppTextField(
            atOnce,
            { atOnce = it.filter(Char::isDigit).take(DIGITS) },
            label = stringResource(R.string.settings_agents_at_once),
            keyboardOptions = numbers,
            error = stringResource(R.string.settings_agents_at_once_note).takeIf { atOnceValue == null }
        )
        if (atOnceValue != null) MutedText(stringResource(R.string.settings_agents_at_once_note))
        AppTextField(
            idle,
            { idle = it.filter(Char::isDigit).take(DIGITS) },
            label = stringResource(R.string.settings_agents_idle),
            keyboardOptions = numbers,
            error = stringResource(R.string.settings_agents_idle_note).takeIf { idleValue == null }
        )
        if (idleValue != null) MutedText(stringResource(R.string.settings_agents_idle_note))
        call.error?.let { AppText(it.message(), color = AppTheme.colors.signal, style = AppTheme.type.secondary) }
    }
}

private val AT_ONCE = 1..10
private val IDLE = 1..1440
private const val DIGITS = 4
