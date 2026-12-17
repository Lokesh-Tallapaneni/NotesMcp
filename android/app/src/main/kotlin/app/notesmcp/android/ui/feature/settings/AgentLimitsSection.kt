package app.notesmcp.android.ui.feature.settings

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.KeyboardType
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.model.ConversationLimits
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.designsystem.components.ActionRow
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppDialog
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.Panel
import app.notesmcp.android.ui.designsystem.components.ValueRow
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import kotlinx.coroutines.launch

/** How many conversations an agent runs at once and when an idle one stops; read and saved on the server. */
class AgentLimitsChoice(
    val load: suspend () -> AppResult<ConversationLimits>,
    val save: suspend (ConversationLimits) -> AppResult<ConversationLimits>
)

/** Agent conversations: the two limits, each a row that opens one dialog to change both. */
@Composable
internal fun AgentLimitsSection(choice: AgentLimitsChoice) {
    var limits by remember { mutableStateOf<ConversationLimits?>(null) }
    var failed by remember { mutableStateOf<AppError?>(null) }
    var editing by rememberSaveable { mutableStateOf(false) }
    var saved by remember { mutableStateOf<ConversationLimits?>(null) }
    LaunchedEffect(choice) {
        when (val result = choice.load()) {
            is AppResult.Success -> limits = result.value
            is AppResult.Failure -> failed = result.error
        }
    }
    Panel {
        Column(verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
            AppText(stringResource(R.string.settings_agents_title), style = AppTheme.type.bodyStrong)
            AppText(
                stringResource(R.string.settings_agents_note),
                style = AppTheme.type.secondary,
                color = AppTheme.colors.ink3
            )
            failed?.let { MutedText(it.message()) }
            limits?.let { now ->
                ValueRow(stringResource(R.string.settings_agents_at_once), { editing = true }, value = "${now.atOnce}")
                ValueRow(stringResource(R.string.settings_agents_idle), {
                    editing = true
                }, value = "${now.idleMinutes}")
            }
            saved?.let { MutedText(stringResource(R.string.settings_agents_saved, it.atOnce, it.idleMinutes)) }
        }
    }
    val now = limits
    if (editing && now != null) {
        AgentLimitsDialog(now, choice.save, close = { editing = false }) { done ->
            limits = done
            saved = done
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
    var error by remember { mutableStateOf<AppError?>(null) }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val atOnceValue = atOnce.toIntOrNull()?.takeIf { it in AT_ONCE }
    val idleValue = idle.toIntOrNull()?.takeIf { it in IDLE }
    val numbers = KeyboardOptions(keyboardType = KeyboardType.Number)
    AppDialog(stringResource(R.string.settings_agents_title), close) {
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
        error?.let { AppText(it.message(), color = AppTheme.colors.signal, style = AppTheme.type.secondary) }
        ActionRow {
            AppButton(stringResource(R.string.action_cancel), close, style = ButtonStyle.QUIET)
            AppButton(stringResource(R.string.action_save), {
                if (atOnceValue != null && idleValue != null) {
                    scope.launch {
                        busy = true
                        when (val result = save(ConversationLimits(idleValue, atOnceValue))) {
                            is AppResult.Success -> onSaved(result.value)
                            is AppResult.Failure -> error = result.error
                        }
                        busy = false
                    }
                }
            }, style = ButtonStyle.PRIMARY, enabled = !busy && atOnceValue != null && idleValue != null, loading = busy)
        }
    }
}

private val AT_ONCE = 1..10
private val IDLE = 1..1440
private const val DIGITS = 4
