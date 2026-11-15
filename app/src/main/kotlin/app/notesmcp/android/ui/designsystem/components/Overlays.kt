package app.notesmcp.android.ui.designsystem.components

import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.union
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Motion
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import kotlinx.coroutines.delay

private const val TOAST_WITH_UNDO_MS = 7000L
private const val TOAST_PLAIN_MS = 3500L
private val DIALOG_MAX_WIDTH = 420.dp
private val TOAST_MAX_WIDTH = 480.dp

/** Counts the bottom sheets that are open so the screen can move controls (the add button) out of their way. */
class SheetTracker {
    var open by mutableIntStateOf(0)
}

val LocalSheetTracker = compositionLocalOf<SheetTracker?> { null }

/** One message shown in the toast. [undo] adds an Undo button and the longer 7 s lifetime. */
data class ToastMessage(val id: Long, val text: String, val undo: (() -> Unit)? = null)

/** Single-slot toast at the bottom: ink fill, 12/16 padding, auto-dismiss (7 s with Undo, 3.5 s without). */
@Composable
fun ToastHost(message: ToastMessage?, onDismiss: (Long) -> Unit, modifier: Modifier = Modifier) {
    val colors = AppTheme.colors
    LaunchedEffect(message?.id) {
        val current = message ?: return@LaunchedEffect
        delay(if (current.undo != null) TOAST_WITH_UNDO_MS else TOAST_PLAIN_MS)
        onDismiss(current.id)
    }
    Box(
        modifier.fillMaxWidth().navigationBarsPadding().padding(Spacing.lg),
        contentAlignment = Alignment.BottomCenter
    ) {
        AnimatedVisibility(
            visible = message != null,
            enter =
            fadeIn(Motion.feedback()) +
                slideInVertically(Motion.movement(reduced = AppTheme.reduceMotion)) { it / 2 },
            exit =
            fadeOut(Motion.feedback()) +
                slideOutVertically(Motion.movement(reduced = AppTheme.reduceMotion)) { it / 2 }
        ) {
            val shown = message ?: return@AnimatedVisibility
            Row(
                Modifier
                    .widthIn(max = TOAST_MAX_WIDTH)
                    .semantics { liveRegion = LiveRegionMode.Polite }
                    .clip(Radii.control)
                    .background(colors.ink)
                    .padding(horizontal = Spacing.lg, vertical = Spacing.md),
                horizontalArrangement = Arrangement.spacedBy(Spacing.lg),
                verticalAlignment = Alignment.CenterVertically
            ) {
                AppText(shown.text, Modifier.weight(1f, fill = false), color = colors.onInk)
                val undo = shown.undo
                if (undo != null) {
                    TouchTarget({
                        undo()
                        onDismiss(shown.id)
                    }) {
                        AppText("Undo", style = AppTheme.type.button, color = colors.onInk)
                    }
                }
            }
        }
    }
}

/** Confirmation or form dialog on a scrim: 20 dp padding, radius 10. */
@Composable
fun AppDialog(
    title: String,
    onDismiss: () -> Unit,
    modifier: Modifier = Modifier,
    content: @Composable ColumnScope.() -> Unit
) {
    Dialog(onDismissRequest = onDismiss, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Panel(
            modifier = modifier.widthIn(max = DIALOG_MAX_WIDTH).padding(Spacing.lg),
            padding = androidx.compose.foundation.layout.PaddingValues(20.dp)
        ) {
            AppText(title, style = AppTheme.type.dialogTitle)
            Column(
                Modifier.padding(top = Spacing.md),
                verticalArrangement = Arrangement.spacedBy(Spacing.md),
                content = content
            )
        }
    }
}

/** Standard two-button confirmation. [danger] colours the confirm action red. */
@Composable
fun ConfirmDialog(
    title: String,
    message: String,
    confirmLabel: String,
    onConfirm: () -> Unit,
    onDismiss: () -> Unit,
    cancelLabel: String = "Cancel",
    danger: Boolean = false
) {
    AppDialog(title, onDismiss) {
        AppText(message, color = AppTheme.colors.ink2)
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(Spacing.sm, Alignment.End)) {
            AppButton(cancelLabel, onDismiss, style = ButtonStyle.QUIET)
            AppButton(confirmLabel, onConfirm, style = if (danger) ButtonStyle.DANGER else ButtonStyle.PRIMARY)
        }
    }
}

/** Bottom sheet with a scrim, grabber and top radius 16; tapping the scrim closes it. */
@Composable
fun BottomSheet(
    visible: Boolean,
    onDismiss: () -> Unit,
    modifier: Modifier = Modifier,
    content: @Composable ColumnScope.() -> Unit
) {
    val colors = AppTheme.colors
    val tracker = LocalSheetTracker.current
    DisposableEffect(visible) {
        if (visible) tracker?.let { it.open++ }
        onDispose { if (visible) tracker?.let { it.open-- } }
    }
    var present by remember { mutableStateOf(visible) }
    if (visible) present = true
    if (!present) return
    BackHandler(enabled = visible, onBack = onDismiss)
    Box(Modifier.fillMaxSize()) {
        AnimatedVisibility(visible = visible, enter = fadeIn(Motion.feedback()), exit = fadeOut(Motion.feedback())) {
            Box(
                Modifier
                    .fillMaxSize()
                    .background(colors.scrim)
                    .clickable(
                        interactionSource = remember {
                            MutableInteractionSource()
                        },
                        indication = null,
                        onClick = onDismiss
                    )
            )
        }
        AnimatedVisibility(
            visible = visible,
            modifier = Modifier.align(Alignment.BottomCenter),
            enter = slideInVertically(Motion.movement(reduced = AppTheme.reduceMotion)) { it },
            exit = slideOutVertically(Motion.movement(reduced = AppTheme.reduceMotion)) { it }
        ) {
            Column(
                modifier
                    .fillMaxWidth()
                    .clip(Radii.sheetTop)
                    .background(colors.surface)
                    .border(Sizes.hairline, colors.line, Radii.sheetTop)
                    .windowInsetsPadding(WindowInsets.ime.union(WindowInsets.navigationBars))
                    .verticalScroll(rememberScrollState())
                    .padding(Spacing.lg),
                verticalArrangement = Arrangement.spacedBy(Spacing.md)
            ) {
                Box(
                    Modifier
                        .align(Alignment.CenterHorizontally)
                        .size(width = Sizes.sheetGrab, height = 4.dp)
                        .clip(CircleShape)
                        .background(colors.lineStrong)
                )
                content()
            }
        }
        LaunchedEffect(visible) {
            if (!visible) {
                delay(Motion.BASE.toLong())
                present = false
            }
        }
    }
}
