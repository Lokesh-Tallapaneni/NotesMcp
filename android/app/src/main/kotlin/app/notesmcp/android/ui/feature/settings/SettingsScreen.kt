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
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.settings.Palette
import app.notesmcp.android.core.settings.SwipeAction
import app.notesmcp.android.domain.model.Account
import app.notesmcp.android.domain.model.KeyScope
import app.notesmcp.android.ui.common.ChoiceButton
import app.notesmcp.android.ui.common.FieldRow
import app.notesmcp.android.ui.common.MAX_ASSIGNEE
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.OnDone
import app.notesmcp.android.ui.common.SheetTitle
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.common.rememberDialogCall
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppDialog
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.Banner
import app.notesmcp.android.ui.designsystem.components.BannerTone
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ConfirmDialog
import app.notesmcp.android.ui.designsystem.components.Panel
import app.notesmcp.android.ui.designsystem.components.SegmentedControl
import app.notesmcp.android.ui.designsystem.components.SwitchRow
import app.notesmcp.android.ui.designsystem.components.ValueRow
import app.notesmcp.android.ui.designsystem.components.asHeading
import app.notesmcp.android.ui.designsystem.components.label
import app.notesmcp.android.ui.designsystem.components.listBottomPadding
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.lock.PinSetup
import app.notesmcp.android.widget.requestPinTodayWidget
import kotlinx.coroutines.launch

@Composable
fun SettingsRoute(
    viewModel: SettingsViewModel,
    local: LocalSettingsViewModel,
    onOpenQueue: () -> Unit,
    modifier: Modifier = Modifier,
    myName: MyName? = null,
    palette: PaletteChoice? = null,
    tabs: TabsChoice? = null,
    agentLimits: AgentLimitsChoice? = null,
    connectedKeys: ConnectedKeysChoice? = null,
    /** Set when the phone has several accounts: this one's name and notifications, and which one signing out ends. */
    thisAccount: ThisAccount? = null
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val localState by local.state.collectAsStateWithLifecycle()
    var remindersDenied by rememberSaveable { mutableStateOf(false) }
    var widgetManual by rememberSaveable { mutableStateOf(false) }
    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        remindersDenied = !granted
        if (granted) local.onEvent(LocalSettingsEvent.SetReminders(true))
    }
    val context = LocalContext.current
    val onLocal: (LocalSettingsEvent) -> Unit = { event ->
        if (event == LocalSettingsEvent.AddWidget) {
            widgetManual = !requestPinTodayWidget(context)
        } else if (event is LocalSettingsEvent.SetReminders && event.on && !notificationsGranted(context)) {
            permission.launch(Manifest.permission.POST_NOTIFICATIONS)
        } else {
            remindersDenied = false
            local.onEvent(event)
        }
    }
    SettingsScreen(
        state,
        viewModel::onEvent,
        modifier,
        onOpenQueue,
        localState,
        onLocal,
        remindersDenied,
        widgetManual,
        myName,
        palette,
        tabs,
        agentLimits,
        connectedKeys,
        thisAccount
    )
}

/** The palette for the web and every phone; [choose] is null while it cannot be changed (offline, view-only key). */
class PaletteChoice(
    val current: Palette,
    val choose: (suspend (Palette) -> AppResult<Unit>)?,
    val unavailable: Int? = null
)

/** "Your name": shown in Settings and saved on the server; [save] is null while it cannot be changed (offline). */
class MyName(val name: String, val save: (suspend (String) -> AppResult<Unit>)?, val unavailable: Int? = null)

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
    remindersDenied: Boolean = false,
    /** True after Add widget found a home screen that cannot add it from here; the hint says how instead. */
    widgetManual: Boolean = false,
    myName: MyName? = null,
    palette: PaletteChoice? = null,
    tabs: TabsChoice? = null,
    agentLimits: AgentLimitsChoice? = null,
    connectedKeys: ConnectedKeysChoice? = null,
    /** Set when the phone has several accounts: this one's name and notifications, and which one signing out ends. */
    thisAccount: ThisAccount? = null
) {
    var swipeSheet by rememberSaveable { mutableStateOf<SwipeSide?>(null) }
    Box(modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        Column(
            Modifier
                .widthIn(max = Sizes.contentMaxWidth)
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .padding(Spacing.lg)
                .padding(bottom = listBottomPadding()),
            verticalArrangement = Arrangement.spacedBy(Spacing.lg)
        ) {
            AppText(
                stringResource(R.string.settings_title),
                Modifier.asHeading(),
                style = AppTheme.type.pageTitle
            )
            // What people change comes first, one topic per section; the server details people rarely touch are last.
            thisAccount?.let { ThisAccountSection(it) }
            if (local != null) PhoneSections(local, onLocal, remindersDenied) { swipeSheet = it }
            if (palette != null) AppearancePanel(palette, local, onLocal)
            tabs?.let { BottomBarPanel(it) }
            if (local != null) {
                SettingsSection(stringResource(R.string.settings_home_screen)) {
                    ValueRow(stringResource(R.string.settings_add_widget), { onLocal(LocalSettingsEvent.AddWidget) })
                    if (widgetManual) {
                        AppText(
                            stringResource(R.string.settings_widget_manual),
                            Modifier.semantics { liveRegion = LiveRegionMode.Polite },
                            style = AppTheme.type.secondary,
                            color = AppTheme.colors.ink2
                        )
                    }
                }
            }
            agentLimits?.let { AgentLimitsSection(it) }
            connectedKeys?.let { ConnectedKeysSection(it) }
            ConnectionSection(state, onOpenQueue, myName)
            AppButton(
                label = stringResource(R.string.settings_sign_out),
                onClick = { onEvent(SettingsUiEvent.AskSignOut) },
                style = ButtonStyle.DANGER
            )
        }
        if (local != null) SwipeSheet(swipeSheet, local, onLocal) { swipeSheet = null }
    }
    if (state.confirmingSignOut) {
        ConfirmDialog(
            title = thisAccount?.let { stringResource(R.string.settings_sign_out_of, it.name) }
                ?: stringResource(R.string.settings_sign_out_title),
            message = stringResource(
                when {
                    thisAccount == null && state.offline -> R.string.settings_sign_out_body_offline
                    thisAccount == null -> R.string.settings_sign_out_body
                    state.offline -> R.string.settings_sign_out_body_one_offline
                    else -> R.string.settings_sign_out_body_one
                }
            ).let { body ->
                if (state.pendingCount > 0) {
                    val pending =
                        pluralStringResource(
                            R.plurals.settings_sign_out_pending,
                            state.pendingCount,
                            state.pendingCount
                        )
                    stringResource(R.string.two_sentences, body, pending)
                } else {
                    body
                }
            },
            confirmLabel = stringResource(R.string.settings_sign_out_confirm),
            cancelLabel = stringResource(R.string.action_cancel),
            onConfirm = { onEvent(SettingsUiEvent.ConfirmSignOut) },
            onDismiss = { onEvent(SettingsUiEvent.DismissSignOut) },
            danger = true
        )
    }
}

/** A titled box holding one topic, with an optional muted line under the title. */
@Composable
internal fun SettingsSection(title: String, hint: String? = null, content: @Composable () -> Unit) {
    Panel {
        Column(verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
            AppText(title, style = AppTheme.type.bodyStrong)
            hint?.let { AppText(it, style = AppTheme.type.secondary, color = AppTheme.colors.ink3) }
            content()
        }
    }
}

/** Where this phone is connected, its key, the server's zone, the send queue and your name: read more than changed. */
@Composable
private fun ConnectionSection(state: SettingsUiState, onOpenQueue: () -> Unit, myName: MyName?) {
    SettingsSection(stringResource(R.string.settings_connection)) {
        state.account?.let { AccountLines(it) }
        if (state.account?.treatedAsAgent == true) {
            Banner(stringResource(R.string.settings_agent_notice), tone = BannerTone.WARNING)
        }
        state.account?.serverTimezone?.let { zone -> ServerZone(zone, state.account.timezoneSource) }
        state.timezoneMismatch?.let {
            Banner(stringResource(R.string.settings_timezone_notice, it.server, it.device))
        }
        ValueRow(stringResource(R.string.queue_open_label), onOpenQueue, value = state.pendingCount.toString())
        myName?.let { YourNameRow(it) }
        if (state.account?.canWrite == false) Banner(stringResource(R.string.quick_add_view_only))
    }
}

@Composable
private fun AccountLines(account: Account) {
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

private fun KeyScope?.label(): Int = when (this) {
    KeyScope.READ -> R.string.settings_scope_read
    KeyScope.WRITE -> R.string.settings_scope_write
    KeyScope.ADMIN -> R.string.settings_scope_admin
    null -> R.string.settings_scope_unknown
}

/** Notifications, Security and Swipe actions: the choices kept on this phone. */
@Composable
private fun PhoneSections(
    state: LocalSettingsUiState,
    onEvent: (LocalSettingsEvent) -> Unit,
    remindersDenied: Boolean,
    openSwipe: (SwipeSide) -> Unit
) {
    SettingsSection(stringResource(R.string.settings_notifications)) {
        SwitchRow(
            label = stringResource(R.string.settings_reminders),
            hint = stringResource(
                if (remindersDenied) R.string.settings_reminders_denied else R.string.settings_reminders_hint
            ),
            checked = state.remindersEnabled,
            enabled = true,
            onCheckedChange = { onEvent(LocalSettingsEvent.SetReminders(it)) }
        )
    }
    SettingsSection(stringResource(R.string.settings_security)) {
        SwitchRow(
            label = stringResource(R.string.settings_lock),
            hint = stringResource(
                when {
                    state.lockRequired -> R.string.settings_lock_required
                    state.lockAvailable -> R.string.settings_lock_hint
                    else -> R.string.settings_lock_unavailable
                }
            ),
            checked = state.lockEnabled || state.lockRequired,
            enabled = !state.lockRequired && (state.lockAvailable || state.lockEnabled),
            onCheckedChange = { onEvent(LocalSettingsEvent.SetLock(it)) }
        )
        if (state.pinOffered) AppPinRow(state, onEvent)
    }
    SettingsSection(stringResource(R.string.settings_swipe), stringResource(R.string.settings_swipe_hint)) {
        SwipeSide.entries.forEach { side ->
            ValueRow(
                stringResource(side.label),
                { openSwipe(side) },
                value = side.current(state).label(),
                opensMenu = true
            )
        }
    }
}

/** The two swipe directions on a row, each with its own setting. */
private enum class SwipeSide(val label: Int) {
    START(R.string.settings_swipe_right_label),
    END(R.string.settings_swipe_left_label);

    fun current(state: LocalSettingsUiState): SwipeAction = if (this == START) state.swipeStart else state.swipeEnd

    fun set(action: SwipeAction): LocalSettingsEvent =
        if (this == START) LocalSettingsEvent.SetSwipeStart(action) else LocalSettingsEvent.SetSwipeEnd(action)
}

/** One direction's four choices, the current one checked; drawn by the screen, outside the scrolling column. */
@Composable
private fun SwipeSheet(
    side: SwipeSide?,
    state: LocalSettingsUiState,
    onEvent: (LocalSettingsEvent) -> Unit,
    close: () -> Unit
) {
    BottomSheet(visible = side != null, onDismiss = close) {
        if (side == null) return@BottomSheet
        SheetTitle(stringResource(side.label))
        SwipeAction.entries.forEach { action ->
            ChoiceButton(action.label(), selected = action == side.current(state)) {
                close()
                onEvent(side.set(action))
            }
        }
    }
}

/** The palette (saved on the server, so the web follows) with the phone-only wallpaper tint under it. */
@Composable
private fun AppearancePanel(
    palette: PaletteChoice,
    local: LocalSettingsUiState?,
    onLocal: (LocalSettingsEvent) -> Unit
) {
    val call = rememberDialogCall<Unit, Unit>("palette")
    Panel {
        Column(verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
            AppText(stringResource(R.string.settings_appearance), style = AppTheme.type.bodyStrong)
            val choose = palette.choose
            if (choose == null) {
                // It cannot be changed from here now, so it reads as information, not as a control.
                FieldRow(stringResource(R.string.settings_palette), stringResource(palette.current.label()))
                palette.unavailable?.let { MutedText(stringResource(it)) }
            } else {
                SegmentedControl(
                    options = Palette.entries.map { it.wire to stringResource(it.label()) },
                    selectedKey = palette.current.wire,
                    onSelect = { wire ->
                        val picked = Palette.parse(wire)
                        if (picked != palette.current) call.submit { choose(picked) }
                    }
                )
                AppText(
                    stringResource(
                        R.string.two_sentences,
                        stringResource(palette.current.hint()),
                        stringResource(R.string.settings_palette_saved)
                    ),
                    style = AppTheme.type.secondary,
                    color = AppTheme.colors.ink3,
                    modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite }
                )
                call.error?.let {
                    AppText(
                        stringResource(R.string.settings_palette_not_saved, it.message()),
                        style = AppTheme.type.secondary,
                        color = AppTheme.colors.signal
                    )
                }
            }
            if (local != null) {
                SwitchRow(
                    label = stringResource(R.string.settings_wallpaper),
                    hint = stringResource(
                        if (local.wallpaperAvailable) {
                            R.string.settings_wallpaper_hint
                        } else {
                            R.string.settings_wallpaper_old
                        }
                    ),
                    checked = local.wallpaperColors && local.wallpaperAvailable,
                    enabled = local.wallpaperAvailable,
                    onCheckedChange = { onLocal(LocalSettingsEvent.SetWallpaperColors(it)) }
                )
                SwitchRow(
                    label = stringResource(R.string.settings_black),
                    hint = stringResource(R.string.settings_black_hint),
                    checked = local.blackWhenDark,
                    enabled = true,
                    onCheckedChange = { onLocal(LocalSettingsEvent.SetBlackWhenDark(it)) }
                )
            }
        }
    }
}

/** The phone bar's tabs, saved on the server so the web's phone bar follows. */
@Composable
private fun BottomBarPanel(tabs: TabsChoice) {
    SettingsSection(stringResource(R.string.phone_tabs_title)) { PhoneTabsPicker(tabs) }
}

private fun Palette.label(): Int = when (this) {
    Palette.GRAPHITE -> R.string.palette_graphite
    Palette.PAPER -> R.string.palette_paper
    Palette.CONSOLE -> R.string.palette_console
}

private fun Palette.hint(): Int = when (this) {
    Palette.GRAPHITE -> R.string.palette_graphite_hint
    Palette.PAPER -> R.string.palette_paper_hint
    Palette.CONSOLE -> R.string.palette_console_hint
}

/** The app's own PIN, offered when the phone has no screen lock; required to stay while the key runs agents. */
@Composable
private fun AppPinRow(state: LocalSettingsUiState, onEvent: (LocalSettingsEvent) -> Unit) {
    var editing by rememberSaveable { mutableStateOf(false) }
    ValueRow(
        stringResource(R.string.settings_app_pin),
        { editing = true },
        value = stringResource(if (state.pinSet) R.string.settings_app_pin_set else R.string.settings_app_pin_unset)
    )
    if (!editing) return
    val close = { editing = false }
    AppDialog(stringResource(R.string.settings_app_pin), close) {
        MutedText(stringResource(R.string.settings_app_pin_hint))
        PinSetup(onSave = {
            onEvent(LocalSettingsEvent.SetPin(it))
            close()
        })
        if (state.pinSet && !state.lockRequired) {
            AppButton(stringResource(R.string.settings_app_pin_remove), {
                onEvent(LocalSettingsEvent.RemovePin)
                close()
            }, style = ButtonStyle.QUIET)
        }
    }
}

/** Local tasks assigned to this name count as mine ("Assigned to me"), on the web and here. */
@Composable
private fun YourNameRow(me: MyName) {
    var editing by rememberSaveable { mutableStateOf(false) }
    ValueRow(
        stringResource(R.string.settings_your_name),
        { if (me.save != null) editing = true },
        value = me.name.ifBlank { stringResource(R.string.settings_your_name_unset) }
    )
    // Changing it needs a connection and a write key: the standard reason is said right under the row.
    me.unavailable?.let { MutedText(stringResource(it)) }
    val save = me.save
    if (editing && save != null) YourNameDialog(me.name, save) { editing = false }
}

@Composable
private fun YourNameDialog(current: String, save: suspend (String) -> AppResult<Unit>, close: () -> Unit) {
    var text by rememberSaveable { mutableStateOf(current) }
    val call = rememberDialogCall<Unit, Unit>("your-name")
    call.OnDone { close() }
    val tooLong = text.trim().length > MAX_ASSIGNEE
    AppDialog(stringResource(R.string.settings_your_name), close, actions = {
        AppButton(stringResource(R.string.action_cancel), close, style = ButtonStyle.QUIET)
        AppButton(stringResource(R.string.action_save), {
            val name = text
            call.submit { save(name) }
        }, style = ButtonStyle.PRIMARY, enabled = !tooLong && text.trim() != current, loading = call.saving)
    }) {
        MutedText(stringResource(R.string.settings_your_name_hint))
        AppTextField(
            text,
            { text = it },
            label = stringResource(R.string.settings_your_name),
            error = when {
                tooLong -> stringResource(R.string.name_too_long, MAX_ASSIGNEE, text.trim().length)
                else -> call.error?.message()
            }
        )
    }
}

/**
 * The server's zone and how it was chosen. A fallback means the server could not find its own zone and uses UTC,
 * so dates may be a day off until NOTESMCP_TIMEZONE is set on the server.
 */
@Composable
private fun ServerZone(zone: String, source: String?) {
    val how = when (source) {
        "setting" -> stringResource(R.string.settings_zone_setting)
        // The detected zone is the default, so it needs no note.
        "fallback" -> stringResource(R.string.settings_zone_fallback)
        else -> null
    }
    FieldRow(stringResource(R.string.settings_server_zone), listOfNotNull(zone, how).joinToString(" · "))
    if (source == "fallback") Banner(stringResource(R.string.settings_zone_fallback_notice), tone = BannerTone.WARNING)
}
