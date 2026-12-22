package app.notesmcp.android.ui.feature.lists

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.mapSaver
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.format.shortFolder
import app.notesmcp.android.domain.model.NewAgent
import app.notesmcp.android.domain.model.NewAgentForm
import app.notesmcp.android.domain.model.RuntimeChoice
import app.notesmcp.android.ui.common.LoadingRows
import app.notesmcp.android.ui.common.OnDone
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.common.rememberDialogCall
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppDialog
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.Chip
import app.notesmcp.android.ui.designsystem.components.LocalCloseDialog
import app.notesmcp.android.ui.designsystem.components.SegmentedControl
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Motion
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** What New agent reads when it opens and what it sends. */
class NewAgentInput(
    val form: suspend () -> AppResult<NewAgentForm>,
    val create: suspend (NewAgent) -> AppResult<String>
)

/** The modes a phone may give; full access ("run any command") is given only on the server's computer. */
private val PHONE_MODES = listOf(
    "read-only" to R.string.agents_new_agent_read_only,
    "edit" to R.string.agents_new_agent_edit,
    "ask" to R.string.agents_new_agent_ask
)
private val MODE_NOTES = mapOf(
    "read-only" to R.string.agents_new_agent_read_only_note,
    "edit" to R.string.agents_new_agent_edit_note,
    "ask" to R.string.agents_new_agent_ask_note
)

/** What the person has filled in; it survives rotation. */
@Stable
private class NewAgentFields {
    var name by mutableStateOf("")
    var role by mutableStateOf("")
    var runtime by mutableStateOf<String?>(null)
    var workdir by mutableStateOf("")
    var mode by mutableStateOf("read-only")
    var model by mutableStateOf("")
    var more by mutableStateOf(false)

    fun toAgent(runtime: String) = NewAgent(
        name = name.trim(),
        role = role.trim().ifEmpty { null },
        runtime = runtime,
        workdir = workdir.trim(),
        mode = mode,
        model = model.trim().ifEmpty { null }
    )
}

/**
 * New agent, as the web's form: name and role, a runtime, a folder (one tap for those other agents use), what
 * it may do, and the model under More options. A refusal stays in the dialog so nothing typed is lost.
 */
@Composable
internal fun NewAgentDialog(input: NewAgentInput, onCreated: (String) -> Unit, onDismiss: () -> Unit) {
    val fields = rememberSaveable(saver = fieldsSaver) { NewAgentFields() }
    val call = rememberDialogCall<NewAgentForm, String>("new-agent")
    var problem by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(input) { call.load(input.form) }
    val form = call.form
    LaunchedEffect(form) {
        if (form != null && fields.runtime == null) fields.runtime = form.runtimes.firstOrNull { it.available }?.runtime
    }
    call.OnDone(onCreated)
    AppDialog(stringResource(R.string.agents_new_agent_title), onDismiss, actions = {
        val nameNeeded = stringResource(R.string.agents_new_agent_name_needed)
        val folderNeeded = stringResource(R.string.agents_new_agent_folder_needed)
        val close = LocalCloseDialog.current ?: onDismiss
        AppButton(stringResource(R.string.action_cancel), close, style = ButtonStyle.QUIET)
        AppButton(
            stringResource(R.string.agents_new_agent_go),
            onClick = {
                val runtime = fields.runtime
                problem = when {
                    fields.name.isBlank() -> nameNeeded
                    fields.workdir.isBlank() -> folderNeeded
                    else -> null
                }
                if (problem == null && runtime != null) {
                    val agent = fields.toAgent(runtime)
                    call.submit { input.create(agent) }
                }
            },
            enabled = form?.runtimes?.any { it.available } == true,
            style = ButtonStyle.PRIMARY,
            loading = call.saving
        )
    }) {
        if (form == null) {
            if (call.error == null) LoadingRows(rows = 2)
        } else {
            AgentFields(form, fields)
        }
        (problem ?: call.error?.message())?.let {
            AppText(it, color = AppTheme.colors.signal, style = AppTheme.type.secondary)
        }
        // A form that failed to load can be read again here, instead of closing and reopening the dialog.
        if (form == null && call.error != null) {
            AppButton(stringResource(R.string.banner_action_retry), {
                call.load(input.form)
            }, style = ButtonStyle.QUIET)
        }
    }
}

@Composable
private fun AgentFields(form: NewAgentForm, fields: NewAgentFields) {
    RowDetail(stringResource(R.string.agents_new_agent_note))
    AppTextField(
        fields.name,
        { fields.name = it.take(MAX_NAME) },
        label = stringResource(R.string.agents_new_agent_name),
        placeholder = stringResource(R.string.agents_new_agent_name_hint)
    )
    AppTextField(
        fields.role,
        { fields.role = it.take(MAX_ROLE) },
        label = stringResource(R.string.agents_new_agent_role),
        placeholder = stringResource(R.string.agents_new_agent_role_hint)
    )
    RuntimeChips(form.runtimes, fields)
    FolderPicker(form, fields)
    ModePicker(form.runtimes.firstOrNull { it.runtime == fields.runtime }, fields)
    AppButton(
        stringResource(R.string.agents_new_agent_more),
        { fields.more = !fields.more },
        style = ButtonStyle.QUIET
    )
    // A fade, not the default expand: opacity is feedback, so it stays under reduced motion.
    AnimatedVisibility(fields.more, enter = fadeIn(Motion.feedback()), exit = fadeOut(Motion.feedback())) {
        AppTextField(
            fields.model,
            { fields.model = it },
            label = stringResource(R.string.agents_new_agent_model),
            placeholder = stringResource(R.string.agents_new_agent_model_hint)
        )
    }
}

/** Each runtime as a chip; one not installed on the server's computer shows, switched off, with why. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun RuntimeChips(runtimes: List<RuntimeChoice>, fields: NewAgentFields) {
    AppText(stringResource(R.string.agents_new_agent_runtime), style = AppTheme.type.captionLabel)
    if (runtimes.none { it.available }) RowDetail(stringResource(R.string.agents_new_agent_none))
    FlowRow(horizontalArrangement = Arrangement.spacedBy(Spacing.xs)) {
        runtimes.forEach { choice ->
            val label = if (choice.available) {
                choice.label
            } else {
                stringResource(R.string.agents_new_agent_not_installed, choice.label)
            }
            Chip(
                label,
                selected = choice.runtime == fields.runtime,
                onClick = if (choice.available) ({ fields.runtime = choice.runtime }) else null
            )
        }
    }
}

/** The folders other agents use, one tap each, above the box for any other. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun FolderPicker(form: NewAgentForm, fields: NewAgentFields) {
    AppText(stringResource(R.string.agents_new_agent_folder), style = AppTheme.type.captionLabel)
    if (form.workdirs.isNotEmpty()) {
        FlowRow(horizontalArrangement = Arrangement.spacedBy(Spacing.xs)) {
            form.workdirs.forEach { dir ->
                Chip(
                    shortFolder(dir),
                    selected = dir == fields.workdir.trim(),
                    onClick = { fields.workdir = dir },
                    description = dir
                )
            }
        }
    }
    AppTextField(
        fields.workdir,
        { fields.workdir = it },
        modifier = Modifier.fillMaxWidth(),
        placeholder = form.workdirExample,
        mono = true
    )
    RowDetail(stringResource(R.string.agents_new_agent_folder_note))
}

/** Read only, Can edit files or Ask me, as far as the runtime allows; full access is said to stay elsewhere. */
@Composable
private fun ModePicker(runtime: RuntimeChoice?, fields: NewAgentFields) {
    val allowed = runtime?.modes.orEmpty().ifEmpty { PHONE_MODES.map { it.first } }
    val options = PHONE_MODES.filter { it.first in allowed }
    val keys = options.map { it.first }
    // A mode this runtime does not offer reads as read-only at once, and is stored as such after the frame.
    val shown = fields.mode.takeIf { it in keys } ?: "read-only"
    LaunchedEffect(shown) { fields.mode = shown }
    AppText(stringResource(R.string.agents_new_agent_may), style = AppTheme.type.captionLabel)
    SegmentedControl(
        options = options.map { it.first to stringResource(it.second) },
        selectedKey = shown,
        onSelect = { fields.mode = it }
    )
    MODE_NOTES[shown]?.let { RowDetail(stringResource(it)) }
    RowDetail(stringResource(R.string.agents_new_agent_full_here_only))
}

private val fieldsSaver = mapSaver(
    save = {
        mapOf(
            "name" to it.name,
            "role" to it.role,
            "runtime" to it.runtime,
            "workdir" to it.workdir,
            "mode" to it.mode,
            "model" to it.model,
            "more" to it.more
        )
    },
    restore = { saved ->
        NewAgentFields().apply {
            name = saved["name"] as String
            role = saved["role"] as String
            runtime = saved["runtime"] as String?
            workdir = saved["workdir"] as String
            mode = saved["mode"] as String
            model = saved["model"] as String
            more = saved["more"] as Boolean
        }
    }
)

private const val MAX_NAME = 80
private const val MAX_ROLE = 120
