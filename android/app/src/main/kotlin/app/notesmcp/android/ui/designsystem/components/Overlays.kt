package app.notesmcp.android.ui.designsystem.components

import android.os.Build
import android.view.Window
import android.view.WindowManager
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.MutableTransitionState
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.Orientation
import androidx.compose.foundation.gestures.draggable
import androidx.compose.foundation.gestures.rememberDraggableState
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.union
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.paneTitle
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.window.DialogWindowProvider
import app.notesmcp.android.R
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Motion
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import kotlin.math.roundToInt
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private val DIALOG_MAX_WIDTH = 420.dp
private val TOAST_MAX_WIDTH = 480.dp

/** Counts the bottom sheets that are open so the screen can move controls (the add button) out of their way. */
class SheetTracker {
    var open by mutableIntStateOf(0)
}

val LocalSheetTracker = compositionLocalOf<SheetTracker?> { null }

/** True while the shell draws the + button over the content's bottom-right corner; toasts then sit above it. */
val LocalAddButtonShown = compositionLocalOf { false }

/** The offline chip floats in the + button's band; a toast then sits above that band, as it does over the +. */
val LocalStatusChipShown = compositionLocalOf { false }

/**
 * The height the toast on screen takes above the list's bottom, so a list can scroll its last row clear of it. Each
 * host reports its own height and the tallest wins, so a host with nothing to show never clears another's toast.
 */
class ToastClearance {
    private val heights = mutableStateMapOf<Any, Dp>()

    val height: Dp get() = heights.values.maxOrNull() ?: 0.dp

    fun report(host: Any, height: Dp) {
        if (height > 0.dp) heights[host] = height else heights.remove(host)
    }
}

/** Set once at the root; null where nothing shares it (a list then keeps only its add-button clearance). */
val LocalToastClearance = compositionLocalOf<ToastClearance?> { null }

/**
 * Which toast host on screen may show: the one with the newest message. A screen with two hosts (a chat's own toast
 * and its catalog's; batch and board on a record type) shows one toast at a time, as one host does.
 */
class ToastTurn {
    var holder: Any? by mutableStateOf(null)
}

/** Set once at the root; null where hosts do not share the screen. */
val LocalToastTurn = staticCompositionLocalOf<ToastTurn?> { null }

/** The bottom padding a list keeps: room for the + button or the status chip where they show, plus any toast. */
@Composable
fun listBottomPadding(): Dp = floatingClearance() + (LocalToastClearance.current?.height ?: 0.dp)

/** Room under content for what floats at the bottom of the shell: the + button or the status chip. */
@Composable
private fun floatingClearance(): Dp =
    if (LocalAddButtonShown.current || LocalStatusChipShown.current) Sizes.fabClearance else Spacing.lg

/** [listBottomPadding] as a lazy list's content padding. */
@Composable
fun listContentPadding(): PaddingValues = PaddingValues(bottom = listBottomPadding())

/**
 * One message shown in the toast. [undo] adds a button and the longer lifetime; [actionLabel] names that button when
 * it is not Undo ("Open").
 */
data class ToastMessage(val id: Long, val text: String, val undo: (() -> Unit)? = null, val actionLabel: String? = null)

/** The one timing spec for toasts, the same numbers as the web app (`NM.TOAST_TIMING`). */
object ToastTiming {
    const val PLAIN_MS = 4000L
    const val ACTION_MS = 8000L
    const val MAX_SHOWN = 1

    fun lifetimeMs(message: ToastMessage): Long = if (message.undo != null) ACTION_MS else PLAIN_MS
}

/**
 * The toasts on screen: newest last, at most [ToastTiming.MAX_SHOWN]; an id already shown is not added twice.
 * Snapshot state, so a host redraws when a toast is added or removed.
 */
class ToastQueue(private val max: Int = ToastTiming.MAX_SHOWN) {
    private val shown = mutableStateListOf<ToastMessage>()
    val items: List<ToastMessage> get() = shown.toList()

    fun add(message: ToastMessage) {
        if (shown.any { it.id == message.id }) return
        shown += message
        while (shown.size > max) shown.removeAt(0)
    }

    fun remove(id: Long) {
        shown.removeAll { it.id == id }
    }
}

/**
 * The toast at the bottom: one at a time with its own lifetime (4 s, 8 s with Undo), fading out when it ends,
 * paused while a finger is on it, and closable with the x. A new message replaces the one before it, so toasts
 * never pile up over the list; the screen keeps only its latest notice, which is the one Undo can reverse.
 */
@Composable
fun ToastHost(message: ToastMessage?, onDismiss: (Long) -> Unit, modifier: Modifier = Modifier) {
    val queue = remember { ToastQueue() }
    val turn = LocalToastTurn.current
    val me = remember { Any() }
    LaunchedEffect(message?.id) {
        message?.let {
            queue.add(it)
            turn?.holder = me
        }
    }
    // Another host showed a newer message: this one's toast is replaced, as a host replaces its own.
    LaunchedEffect(turn?.holder) {
        if (turn != null && turn.holder !== me && queue.items.isNotEmpty()) {
            queue.items.toList().forEach {
                queue.remove(it.id)
                onDismiss(it.id)
            }
        }
    }
    DisposableEffect(turn) { onDispose { if (turn?.holder === me) turn.holder = null } }
    // Above the + button when it is there, so the button never covers the message or its Undo; above the keyboard too.
    val bottom = floatingClearance()
    val clearance = LocalToastClearance.current
    val density = LocalDensity.current
    DisposableEffect(clearance) { onDispose { clearance?.report(me, 0.dp) } }
    Box(
        modifier
            .fillMaxWidth()
            .windowInsetsPadding(WindowInsets.ime.union(WindowInsets.navigationBars))
            .padding(start = Spacing.lg, end = Spacing.lg, bottom = bottom),
        contentAlignment = Alignment.BottomCenter
    ) {
        Column(
            Modifier.onSizeChanged { size ->
                // Nothing on screen measures zero; a toast adds its own height and a gap above the rows.
                clearance?.report(me, if (size.height == 0) 0.dp else with(density) { size.height.toDp() } + Spacing.sm)
            },
            verticalArrangement = Arrangement.spacedBy(Spacing.sm),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            queue.items.forEach { toast ->
                key(toast.id) {
                    ToastCard(toast, onClosed = {
                        queue.remove(toast.id)
                        onDismiss(toast.id)
                    })
                }
            }
        }
    }
}

@Composable
private fun ToastCard(toast: ToastMessage, onClosed: () -> Unit) {
    val colors = AppTheme.colors
    val dismissLabel = stringResource(R.string.toast_dismiss)
    val visible = remember { MutableTransitionState(false).apply { targetState = true } }
    var held by remember { mutableStateOf(false) }
    LaunchedEffect(toast.id, held) {
        if (!held) {
            delay(ToastTiming.lifetimeMs(toast))
            visible.targetState = false
        }
    }
    LaunchedEffect(visible.currentState, visible.targetState) {
        if (!visible.currentState && !visible.targetState) onClosed()
    }
    AnimatedVisibility(
        visibleState = visible,
        enter =
        fadeIn(Motion.feedback()) + slideInVertically(Motion.movement(reduced = AppTheme.reduceMotion)) { it / 2 },
        exit =
        fadeOut(Motion.feedback()) + slideOutVertically(Motion.movement(reduced = AppTheme.reduceMotion)) { it / 2 }
    ) {
        Row(
            Modifier
                .widthIn(max = TOAST_MAX_WIDTH)
                .semantics { liveRegion = LiveRegionMode.Polite }
                .pointerInput(Unit) {
                    awaitPointerEventScope {
                        while (true) held = awaitPointerEvent().changes.any { it.pressed }
                    }
                }
                .clip(Radii.control)
                .background(colors.ink)
                .padding(horizontal = Spacing.lg, vertical = Spacing.md),
            horizontalArrangement = Arrangement.spacedBy(Spacing.lg),
            verticalAlignment = Alignment.CenterVertically
        ) {
            AppText(toast.text, Modifier.weight(1f, fill = false), color = colors.onInk)
            val undo = toast.undo
            if (undo != null) {
                TouchTarget({
                    undo()
                    visible.targetState = false
                }) {
                    AppText(
                        toast.actionLabel ?: stringResource(R.string.action_undo),
                        style = AppTheme.type.button,
                        color = colors.onInk
                    )
                }
            }
            TouchTarget({ visible.targetState = false }) {
                AppText(
                    "×",
                    Modifier.semantics { contentDescription = dismissLabel },
                    style = AppTheme.type.button,
                    color = colors.onInk
                )
            }
        }
    }
}

/**
 * Confirmation or form dialog on a scrim: 20 dp padding, radius 10. On a short or zoomed screen [content] scrolls
 * while [actions] (Cancel and the main action) stay in view below it, above the keyboard.
 */
@Composable
fun AppDialog(
    title: String,
    onDismiss: () -> Unit,
    modifier: Modifier = Modifier,
    actions: (@Composable RowScope.() -> Unit)? = null,
    content: @Composable ColumnScope.() -> Unit
) {
    var shown by remember { mutableStateOf(false) }
    var closing by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val reduced = AppTheme.reduceMotion
    // Backdrop tap, back and Cancel play the exit (shorter than the entrance) and then report the dismissal.
    val close: () -> Unit = {
        if (!closing) {
            closing = true
            scope.launch {
                shown = false
                delay(Motion.FAST.toLong())
                onDismiss()
            }
        }
    }
    Dialog(onDismissRequest = close, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        LaunchedEffect(Unit) { shown = true }
        AnimatedVisibility(
            visible = shown,
            enter = fadeIn(Motion.feedback(Motion.BASE)) +
                scaleIn(Motion.movement(Motion.BASE, reduced), initialScale = DIALOG_SCALE_FROM),
            exit = fadeOut(Motion.feedback(Motion.FAST)) +
                scaleOut(Motion.movement(Motion.FAST, reduced), targetScale = DIALOG_SCALE_FROM)
        ) {
            CompositionLocalProvider(LocalCloseDialog provides close) {
                Panel(
                    modifier = modifier
                        .windowInsetsPadding(WindowInsets.ime)
                        .widthIn(max = DIALOG_MAX_WIDTH)
                        .padding(Spacing.lg),
                    padding = androidx.compose.foundation.layout.PaddingValues(20.dp)
                ) {
                    AppText(title, style = AppTheme.type.dialogTitle)
                    Column(
                        Modifier
                            .weight(1f, fill = false)
                            .padding(top = Spacing.md)
                            .verticalScroll(rememberScrollState()),
                        verticalArrangement = Arrangement.spacedBy(Spacing.md)
                    ) { InsetApplied { content() } }
                    if (actions != null) ActionRow(Modifier.padding(top = Spacing.md), content = actions)
                }
            }
        }
    }
}

private const val DIALOG_SCALE_FROM = 0.94f

/** Closes the dialog it is read in with its exit motion; null outside a dialog. */
val LocalCloseDialog = compositionLocalOf<(() -> Unit)?> { null }

/** Standard two-button confirmation. [danger] colours the confirm action red. */
@Composable
fun ConfirmDialog(
    title: String,
    message: String,
    confirmLabel: String,
    onConfirm: () -> Unit,
    onDismiss: () -> Unit,
    cancelLabel: String = stringResource(R.string.action_cancel),
    danger: Boolean = false
) {
    AppDialog(title, onDismiss, actions = {
        AppButton(cancelLabel, LocalCloseDialog.current ?: onDismiss, style = ButtonStyle.QUIET)
        AppButton(confirmLabel, onConfirm, style = if (danger) ButtonStyle.DANGER else ButtonStyle.PRIMARY)
    }) {
        AppText(message, color = AppTheme.colors.ink2)
    }
}

/**
 * A dialog's or form's Cancel and Save (or Keep and Delete): on the right, the main action last, where the eye ends,
 * the same in every dialog, form and in-place editor.
 */
@Composable
fun ActionRow(modifier: Modifier = Modifier, content: @Composable RowScope.() -> Unit) {
    Row(
        modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm, Alignment.End),
        verticalAlignment = Alignment.CenterVertically,
        content = content
    )
}

/**
 * Bottom sheet with a scrim, grabber and top radius 16. It is drawn in its own window, so TalkBack stays inside it
 * (it is announced as [paneTitle]) and Back closes it; tapping the scrim or dragging the grabber down closes it too.
 * It stops below the status bar, and its content scrolls.
 */
@Composable
fun BottomSheet(
    visible: Boolean,
    onDismiss: () -> Unit,
    modifier: Modifier = Modifier,
    paneTitle: String = stringResource(R.string.a11y_sheet),
    content: @Composable ColumnScope.() -> Unit
) {
    val tracker = LocalSheetTracker.current
    DisposableEffect(visible) {
        if (visible) tracker?.let { it.open++ }
        onDispose { if (visible) tracker?.let { it.open-- } }
    }
    var present by remember { mutableStateOf(visible) }
    if (visible) present = true
    if (!present) return
    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(
            dismissOnBackPress = visible,
            dismissOnClickOutside = false,
            usePlatformDefaultWidth = false,
            decorFitsSystemWindows = false
        )
    ) {
        val window = (LocalView.current.parent as? DialogWindowProvider)?.window
        LaunchedEffect(window) {
            // The sheet draws its own scrim, which fades with it; the window's dim would double it.
            window?.setDimAmount(0f)
            window?.let(::coverTheWholeScreen)
        }
        SheetFrame(visible, onDismiss, modifier, paneTitle, content)
    }
    LaunchedEffect(visible) {
        if (!visible) {
            delay(Motion.BASE.toLong())
            present = false
        }
    }
}

/**
 * From Android 11 a dialog's window stays clear of the system bars and the camera cutout while its content is laid
 * out for the whole display, so the sheet's last rows (the Menu's Settings) fell below the screen. The sheet pads for
 * the bars itself, so its window covers them, as the activity's does.
 */
private fun coverTheWholeScreen(window: Window) {
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
        window.attributes = window.attributes.apply {
            fitInsetsTypes = 0
            layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS
        }
    }
}

/** The scrim and the sheet inside [BottomSheet]'s window. */
@Composable
internal fun SheetFrame(
    visible: Boolean,
    onDismiss: () -> Unit,
    modifier: Modifier,
    paneTitle: String,
    content: @Composable ColumnScope.() -> Unit
) {
    val colors = AppTheme.colors
    val reduced = AppTheme.reduceMotion
    val drag = remember { Animatable(0f) }
    val scope = rememberCoroutineScope()
    val dismissAt = with(LocalDensity.current) { SHEET_DISMISS_DRAG.toPx() }
    // Starts hidden and is then told [visible], so a sheet composed already open still slides in (as ToastCard).
    val shown = remember { MutableTransitionState(false) }
    shown.targetState = visible
    Box(Modifier.fillMaxSize()) {
        AnimatedVisibility(visibleState = shown, enter = fadeIn(Motion.feedback()), exit = fadeOut(Motion.feedback())) {
            Box(
                Modifier
                    .fillMaxSize()
                    .background(colors.scrim)
                    .clickable(
                        interactionSource = remember { MutableInteractionSource() },
                        indication = null,
                        onClickLabel = stringResource(R.string.a11y_close_sheet),
                        onClick = onDismiss
                    )
            )
        }
        AnimatedVisibility(
            visibleState = shown,
            modifier = Modifier
                .align(Alignment.BottomCenter)
                .windowInsetsPadding(WindowInsets.statusBars)
                .padding(top = Spacing.xl),
            enter = slideInVertically(Motion.movement(reduced = reduced)) { it },
            exit = slideOutVertically(Motion.movement(reduced = reduced)) { it }
        ) {
            Column(
                modifier
                    .offset { IntOffset(0, drag.value.roundToInt()) }
                    .widthIn(max = SHEET_MAX_WIDTH)
                    .fillMaxWidth()
                    .clip(Radii.sheetTop)
                    .background(colors.surface)
                    .border(Sizes.hairline, colors.line, Radii.sheetTop)
                    .semantics { this.paneTitle = paneTitle }
                    .windowInsetsPadding(WindowInsets.ime.union(WindowInsets.navigationBars))
            ) {
                // The grabber row takes the drag (the content below keeps its own scrolling): past a threshold the
                // sheet closes, short of it the sheet springs back.
                Box(
                    Modifier
                        .fillMaxWidth()
                        .height(Sizes.touchTarget)
                        .draggable(
                            orientation = Orientation.Vertical,
                            state = rememberDraggableState { dy ->
                                scope.launch { drag.snapTo((drag.value + dy).coerceAtLeast(0f)) }
                            },
                            onDragStopped = {
                                if (drag.value >
                                    dismissAt
                                ) {
                                    onDismiss()
                                } else {
                                    drag.animateTo(0f, Motion.movement(reduced = reduced))
                                }
                            }
                        ),
                    contentAlignment = Alignment.Center
                ) {
                    Box(
                        Modifier
                            .size(width = Sizes.sheetGrab, height = 4.dp)
                            .clip(CircleShape)
                            .background(colors.lineStrong)
                    )
                }
                Column(
                    Modifier
                        .verticalScroll(rememberScrollState())
                        .padding(start = Spacing.lg, end = Spacing.lg, bottom = Spacing.lg),
                    verticalArrangement = Arrangement.spacedBy(Spacing.md)
                ) { InsetApplied { content() } }
            }
        }
    }
}

private val SHEET_DISMISS_DRAG = 96.dp

/** A sheet's width on a wide window, centred, as the web's (`min(100%, 640px)`). */
private val SHEET_MAX_WIDTH = 640.dp
