package app.notesmcp.android.ui.feature.connect

import androidx.annotation.StringRes
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.data.repository.ConnectFailure
import app.notesmcp.android.data.repository.ConnectStep
import app.notesmcp.android.domain.address.AddressResult
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppIcon
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.Banner
import app.notesmcp.android.ui.designsystem.components.BannerTone
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.CheckboxRow
import app.notesmcp.android.ui.designsystem.components.ConfirmDialog
import app.notesmcp.android.ui.designsystem.components.Panel
import app.notesmcp.android.ui.designsystem.components.SegmentedControl
import app.notesmcp.android.ui.designsystem.components.TouchTarget
import app.notesmcp.android.ui.designsystem.components.asHeading
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.icons.StatusIcon
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

@Composable
fun ConnectRoute(
    viewModel: ConnectViewModel,
    modifier: Modifier = Modifier,
    keyLeftWorking: Boolean = false,
    @StringRes title: Int = R.string.connect_title,
    onCancel: (() -> Unit)? = null
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val context = LocalContext.current
    // Said under the Scan button, where the person is looking, rather than in a system toast.
    var scanProblem by remember { mutableStateOf<Int?>(null) }
    ConnectScreen(state, viewModel::onEvent, modifier, keyLeftWorking, scanProblem, title, onCancel, onScan = {
        scanProblem = null
        startQrScan(context) { result ->
            when (result) {
                is ScanResult.Link -> viewModel.onEvent(
                    ConnectUiEvent.Prefill(result.address, result.key, connectNow = true)
                )
                ScanResult.NotOurs -> scanProblem = R.string.connect_scan_not_ours
                ScanResult.Unavailable -> scanProblem = R.string.connect_scan_unavailable
            }
        }
    })
}

/**
 * The reason it failed, right under Connect, then the checklist. A new error scrolls into view in case the screen is
 * short; Connect also closes the keyboard, so the reason is not hidden under it.
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun Outcome(state: ConnectUiState) {
    val requester = remember { BringIntoViewRequester() }
    LaunchedEffect(state.failure) { if (state.failure != null) requester.bringIntoView() }
    Column(verticalArrangement = Arrangement.spacedBy(Spacing.lg)) {
        state.failure?.let { Banner(it.message(), Modifier.bringIntoViewRequester(requester), tone = BannerTone.ERROR) }
        if (state.showSteps) Steps(state)
    }
}

@Composable
fun ConnectScreen(
    state: ConnectUiState,
    onEvent: (ConnectUiEvent) -> Unit,
    modifier: Modifier = Modifier,
    keyLeftWorking: Boolean = false,
    @StringRes scanProblem: Int? = null,
    @StringRes title: Int = R.string.connect_title,
    /** Leaves without connecting; null on the first sign-in, where there is nothing to go back to. */
    onCancel: (() -> Unit)? = null,
    onScan: () -> Unit = {}
) {
    Box(
        modifier.fillMaxSize().background(AppTheme.colors.bg).safeDrawingPadding().imePadding(),
        contentAlignment = Alignment.TopCenter
    ) {
        Column(
            Modifier
                .widthIn(max = Sizes.formMaxWidth)
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(Spacing.lg),
            verticalArrangement = Arrangement.spacedBy(Spacing.lg)
        ) {
            AppText(
                stringResource(title),
                Modifier.asHeading(),
                style = AppTheme.type.pageTitle
            )
            // Signed out offline: the key was not ended on the server, so say where to end it.
            if (keyLeftWorking) AppText(stringResource(R.string.connect_key_still_works), color = AppTheme.colors.ink2)
            val intro = if (state.usePassword) R.string.connect_intro_password else R.string.connect_intro
            AppText(stringResource(intro), color = AppTheme.colors.ink2)
            SegmentedControl(
                options = listOf(
                    KEY_METHOD to stringResource(R.string.connect_method_key),
                    PASSWORD_METHOD to stringResource(R.string.connect_method_password)
                ),
                selectedKey = if (state.usePassword) PASSWORD_METHOD else KEY_METHOD,
                onSelect = { onEvent(ConnectUiEvent.UsePassword(it == PASSWORD_METHOD)) }
            )
            // Scanning is the easy way in, so it is the main button until the fields are typed; then Connect is.
            val typed = state.ready
            if (!state.usePassword) {
                AppButton(
                    label = stringResource(R.string.connect_scan),
                    onClick = onScan,
                    modifier = Modifier.fillMaxWidth(),
                    style = if (typed) ButtonStyle.DEFAULT else ButtonStyle.PRIMARY,
                    fillWidth = true
                )
                scanProblem?.let {
                    AppText(
                        stringResource(it),
                        Modifier.semantics { liveRegion = LiveRegionMode.Polite },
                        color = AppTheme.colors.signal,
                        style = AppTheme.type.secondary
                    )
                }
            }
            val keyboard = LocalSoftwareKeyboardController.current
            val focusManager = LocalFocusManager.current
            val submit = {
                keyboard?.hide()
                focusManager.clearFocus()
                onEvent(ConnectUiEvent.Submit)
            }
            Fields(state, onEvent, submit)
            if (state.offerInsecureOverride) {
                InsecureOverride(state.allowInsecure) {
                    onEvent(ConnectUiEvent.AllowInsecureChanged(it))
                }
            }
            // Connect sits above the checklist and the error, so what appears after a tap grows below it and the
            // button does not move under the finger.
            AppButton(
                label = stringResource(if (state.working) R.string.connect_button_working else R.string.connect_button),
                onClick = submit,
                modifier = Modifier.fillMaxWidth(),
                style = if (typed) ButtonStyle.PRIMARY else ButtonStyle.DEFAULT,
                enabled = !state.working,
                fillWidth = true,
                loading = state.working
            )
            onCancel?.let {
                AppButton(
                    label = stringResource(R.string.action_cancel),
                    onClick = it,
                    modifier = Modifier.fillMaxWidth(),
                    fillWidth = true
                )
            }
            if (state.showSteps || state.failure != null) Outcome(state)
        }
    }
    state.confirmDiscard?.let { unsent ->
        ConfirmDialog(
            title = stringResource(R.string.connect_discard_title),
            message = pluralStringResource(R.plurals.connect_discard_message, unsent, unsent),
            confirmLabel = stringResource(R.string.connect_discard_confirm),
            onConfirm = { onEvent(ConnectUiEvent.ConfirmDiscard) },
            onDismiss = { onEvent(ConnectUiEvent.CancelDiscard) },
            cancelLabel = stringResource(R.string.action_cancel),
            danger = true
        )
    }
}

@Composable
private fun Fields(state: ConnectUiState, onEvent: (ConnectUiEvent) -> Unit, submit: () -> Unit) {
    // No field takes the cursor on arrival: the keyboard would cover Scan QR code, the easy way in.
    Column(verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
        AppTextField(
            value = state.address,
            onValueChange = { onEvent(ConnectUiEvent.AddressChanged(it)) },
            label = stringResource(R.string.connect_url_label),
            placeholder = stringResource(R.string.connect_url_placeholder),
            error = if (state.addressMissing) stringResource(R.string.connect_error_empty) else null,
            enabled = !state.working,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Next)
        )
        if (state.usePassword) {
            PasswordFields(state, onEvent, submit)
            return@Column
        }
        AppTextField(
            value = state.key,
            onValueChange = { onEvent(ConnectUiEvent.KeyChanged(it)) },
            label = stringResource(R.string.connect_key_label),
            placeholder = stringResource(R.string.connect_key_placeholder),
            error = if (state.keyMissing) stringResource(R.string.connect_error_key_empty) else null,
            enabled = !state.working,
            mono = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Done),
            keyboardActions = KeyboardActions(onDone = { submit() }),
            visualTransformation = if (state.keyVisible) VisualTransformation.None else PasswordVisualTransformation(),
            trailing = { ShowKeyButton(state.keyVisible) { onEvent(ConnectUiEvent.ToggleKeyVisible) } }
        )
        AppText(
            stringResource(R.string.connect_key_help),
            style = AppTheme.type.secondary,
            color = AppTheme.colors.ink3
        )
    }
}

@Composable
private fun PasswordFields(state: ConnectUiState, onEvent: (ConnectUiEvent) -> Unit, submit: () -> Unit) {
    AppTextField(
        value = state.password,
        onValueChange = { onEvent(ConnectUiEvent.PasswordChanged(it)) },
        label = stringResource(R.string.connect_password_label),
        error = if (state.passwordMissing) stringResource(R.string.connect_error_password_empty) else null,
        enabled = !state.working,
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Next),
        visualTransformation = if (state.keyVisible) VisualTransformation.None else PasswordVisualTransformation(),
        trailing = {
            ShowKeyButton(
                state.keyVisible,
                show = R.string.connect_show_password,
                hide = R.string.connect_hide_password
            ) { onEvent(ConnectUiEvent.ToggleKeyVisible) }
        }
    )
    AppTextField(
        value = state.code,
        onValueChange = { onEvent(ConnectUiEvent.CodeChanged(it)) },
        label = stringResource(R.string.connect_code_label),
        placeholder = stringResource(R.string.connect_code_placeholder),
        error = if (state.codeMissing) stringResource(R.string.connect_error_code_empty) else null,
        enabled = !state.working,
        mono = true,
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Ascii, imeAction = ImeAction.Done),
        keyboardActions = KeyboardActions(onDone = { submit() })
    )
    CheckboxRow(
        stringResource(R.string.connect_run_agents),
        state.runAgents,
        { onEvent(ConnectUiEvent.RunAgentsChanged(it)) },
        hint = stringResource(R.string.connect_run_agents_help)
    )
    AppText(
        stringResource(R.string.connect_password_help),
        style = AppTheme.type.secondary,
        color = AppTheme.colors.ink3
    )
}

private const val KEY_METHOD = "key"
private const val PASSWORD_METHOD = "password"

/** The eye in the key or password field: shows it, or hides it again; TalkBack reads which. */
@Composable
private fun ShowKeyButton(
    visible: Boolean,
    show: Int = R.string.connect_show_key,
    hide: Int = R.string.connect_hide_key,
    onToggle: () -> Unit
) {
    TouchTarget(onToggle, description = stringResource(if (visible) hide else show)) {
        val eye = if (visible) R.drawable.ic_eye_off else R.drawable.ic_eye
        AppIcon(eye, tint = AppTheme.colors.ink2, size = Spacing.lg)
    }
}

@Composable
private fun Steps(state: ConnectUiState) {
    Panel(Modifier.fillMaxWidth()) {
        state.steps.forEach { step ->
            Row(
                Modifier.padding(vertical = Spacing.xs),
                horizontalArrangement = Arrangement.spacedBy(Spacing.md),
                verticalAlignment = Alignment.CenterVertically
            ) {
                StatusIcon(
                    when (step.status) {
                        StepStatus.PENDING -> ItemStatus.OPEN
                        StepStatus.RUNNING -> ItemStatus.WAITING
                        StepStatus.DONE -> ItemStatus.DONE
                        StepStatus.FAILED -> ItemStatus.OVERDUE
                    },
                    description = stringResource(step.status.label())
                )
                AppText(stringResource(step.step.label()))
            }
        }
    }
}

/** The step's own state in words; the glyph is borrowed from task status, its meaning is not. */
private fun StepStatus.label(): Int = when (this) {
    StepStatus.PENDING -> R.string.connect_status_pending
    StepStatus.RUNNING -> R.string.connect_status_running
    StepStatus.DONE -> R.string.connect_status_done
    StepStatus.FAILED -> R.string.connect_status_failed
}

@Composable
private fun InsecureOverride(checked: Boolean, onChange: (Boolean) -> Unit) {
    CheckboxRow(stringResource(R.string.connect_allow_http), checked, onChange)
}

private fun ConnectStep.label(): Int = when (this) {
    ConnectStep.REACHABLE -> R.string.connect_step_reachable
    ConnectStep.KEY -> R.string.connect_step_key
    ConnectStep.IDENTITY -> R.string.connect_step_identity
    ConnectStep.REQUIREMENTS -> R.string.connect_step_requirements
}

@Composable
private fun ConnectFailure.message(): String = when (this) {
    is ConnectFailure.BadAddress -> stringResource(
        when (reason) {
            AddressResult.Reason.EMPTY -> R.string.connect_error_empty
            AddressResult.Reason.MALFORMED -> R.string.connect_error_malformed
            AddressResult.Reason.PLAIN_HTTP_PUBLIC -> R.string.connect_error_plain_http
        }
    )
    ConnectFailure.Unreachable -> stringResource(R.string.connect_error_unreachable)
    ConnectFailure.NotAnswering -> stringResource(R.string.connect_error_not_answering)
    ConnectFailure.NotNotesMcp -> stringResource(R.string.connect_error_not_notesmcp)
    ConnectFailure.KeyRejected -> stringResource(R.string.connect_error_key_rejected)
    ConnectFailure.SignInRefused -> stringResource(R.string.connect_error_sign_in_refused)
    ConnectFailure.AlreadyHere -> stringResource(R.string.connect_error_already_here)
    ConnectFailure.SignInNotSetUp -> stringResource(R.string.connect_error_sign_in_not_set_up)
    ConnectFailure.AgentKey -> stringResource(R.string.connect_error_agent_key)
    is ConnectFailure.RateLimited -> stringResource(R.string.connect_error_rate_limited, seconds.toInt())
    ConnectFailure.ServerTrouble -> stringResource(R.string.connect_error_server)
    ConnectFailure.Unknown -> stringResource(R.string.connect_error_unknown)
}
