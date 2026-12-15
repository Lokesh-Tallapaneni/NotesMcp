package app.notesmcp.android.ui.feature.tasks

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.clearAndSetSemantics
import app.notesmcp.android.R
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.edit.SnoozeChoices
import app.notesmcp.android.domain.edit.inverse
import app.notesmcp.android.domain.model.Priority
import app.notesmcp.android.ui.common.AssigneeDialog
import app.notesmcp.android.ui.common.CompleteHaptic
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.buzzes
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.common.namedDoneText
import app.notesmcp.android.ui.common.snoozeChoiceText
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ToastHost
import app.notesmcp.android.ui.designsystem.components.ToastMessage
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.feature.item.ClockContext
import app.notesmcp.android.ui.feature.item.labelRes

/**
 * The selection belongs to the rows in view: it is dropped when [key] (what decides which rows are shown) changes
 * and when the screen is left, so an action never reaches a row that is no longer on screen.
 */
@Composable
fun ClearSelectionWhenRowsChange(key: Any?, onEvent: (BatchEvent) -> Unit) {
    val clear = rememberUpdatedState { onEvent(BatchEvent.ClearSelection) }
    LaunchedEffect(key) { clear.value() }
    DisposableEffect(Unit) { onDispose { clear.value() } }
}

/**
 * Back clears a selection before it does anything else. Call it from the screen, outside the scrolling list (a header
 * scrolled away leaves composition), and after the screen's other Back handlers, so this one runs first.
 */
@Composable
fun ClearSelectionOnBack(state: BatchUiState, onEvent: (BatchEvent) -> Unit) {
    BackHandler(enabled = state.selecting) { onEvent(BatchEvent.ClearSelection) }
}

/** Which batch sheet is open; drawn by the screen, outside the scrolling list. */
enum class BatchSheet { NONE, SNOOZE, PRIORITY, ASSIGN }

/**
 * The screen header while rows are selected: [header] keeps its place (drawn invisible, so the list does not move)
 * and the selection bar is drawn over the same space.
 */
@Composable
fun SelectionHeader(
    state: BatchUiState,
    onEvent: (BatchEvent) -> Unit,
    onOpenSheet: (BatchSheet) -> Unit,
    header: @Composable () -> Unit
) {
    Box(Modifier.fillMaxWidth()) {
        val hidden = if (state.selecting) Modifier.alpha(0f).clearAndSetSemantics {} else Modifier
        Box(hidden) { header() }
        // The bar takes the touches over the hidden header, so nothing under it can be tapped by accident.
        if (state.selecting) {
            BatchBar(
                state,
                onEvent,
                onOpenSheet,
                Modifier.matchParentSize().pointerInput(Unit) {
                    awaitPointerEventScope { while (true) awaitPointerEvent() }
                }
            )
        }
    }
}

/** What is selected and what can be done to it, on one line so it fits over the header it replaces. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun BatchBar(
    state: BatchUiState,
    onEvent: (BatchEvent) -> Unit,
    onOpenSheet: (BatchSheet) -> Unit,
    modifier: Modifier = Modifier
) {
    val available = state.canWrite && state.online && !state.busy
    val queueAvailable = state.canWrite && !state.busy
    val explain = { onEvent(BatchEvent.TappedUnavailable) }
    val run = { action: ItemAction -> onEvent(BatchEvent.RunOnSelection(action)) }
    Row(
        modifier.fillMaxWidth().background(AppTheme.colors.bg).padding(horizontal = Spacing.lg),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
        verticalAlignment = Alignment.CenterVertically
    ) {
        AppText(
            pluralStringResource(R.plurals.batch_selected, state.selected.size, state.selected.size),
            style = AppTheme.type.bodyStrong,
            maxLines = 1
        )
        // Wraps rather than scrolls, so at a large font every action stays on screen.
        FlowRow(
            Modifier.weight(1f).padding(vertical = Spacing.xs),
            horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
            verticalArrangement = Arrangement.spacedBy(Spacing.xs)
        ) {
            Guarded(queueAvailable, explain) {
                AppButton(
                    stringResource(R.string.action_complete),
                    { run(ItemAction.Complete()) },
                    style = ButtonStyle.PRIMARY,
                    enabled = queueAvailable,
                    loading = state.busy
                )
            }
            Guarded(queueAvailable, explain) {
                AppButton(stringResource(R.string.action_snooze), {
                    onOpenSheet(BatchSheet.SNOOZE)
                }, enabled = queueAvailable)
            }
            Guarded(available, explain) {
                AppButton(stringResource(R.string.action_archive), { run(ItemAction.Archive) }, enabled = available)
            }
            Guarded(available, explain) {
                AppButton(stringResource(R.string.batch_priority), {
                    onOpenSheet(BatchSheet.PRIORITY)
                }, enabled = available)
            }
            Guarded(available, explain) {
                AppButton(stringResource(R.string.batch_assign), {
                    onOpenSheet(BatchSheet.ASSIGN)
                }, enabled = available)
            }
            AppButton(
                stringResource(R.string.action_cancel),
                { onEvent(BatchEvent.ClearSelection) },
                style = ButtonStyle.QUIET
            )
        }
    }
}

/** The snooze and priority choices for the selection. */
@Composable
fun BatchSheets(sheet: BatchSheet, clock: ClockContext, close: () -> Unit, onEvent: (BatchEvent) -> Unit) {
    val run = { action: ItemAction ->
        close()
        onEvent(BatchEvent.RunOnSelection(action))
    }
    BottomSheet(visible = sheet == BatchSheet.SNOOZE, onDismiss = close) {
        AppText(stringResource(R.string.snooze_title), style = AppTheme.type.dialogTitle)
        SnoozeChoices.offered(clock.now, clock.zone).forEach { choice ->
            AppButton(
                snoozeChoiceText(choice, clock.now, clock.zone),
                { run(ItemAction.Snooze(SnoozeChoices.until(choice, clock.now, clock.zone))) },
                Modifier.fillMaxWidth(),
                style = ButtonStyle.QUIET,
                fillWidth = true
            )
        }
    }
    if (sheet == BatchSheet.ASSIGN) {
        AssigneeDialog(
            stringResource(R.string.batch_assign_title),
            null,
            null,
            { run(ItemAction.SetAssignee(it)) },
            close
        )
    }
    BottomSheet(visible = sheet == BatchSheet.PRIORITY, onDismiss = close) {
        AppText(stringResource(R.string.batch_priority), style = AppTheme.type.dialogTitle)
        Priority.entries.forEach { level ->
            AppButton(
                stringResource(level.labelRes()),
                { run(ItemAction.SetPriority(level)) },
                Modifier.fillMaxWidth(),
                style = ButtonStyle.QUIET,
                fillWidth = true
            )
        }
    }
}

/** The message after a batch: all done, some done, or why none were. */
@Composable
fun BatchToast(notice: BatchNotice?, onEvent: (BatchEvent) -> Unit, modifier: Modifier = Modifier) {
    CompleteHaptic(
        id = notice?.id,
        completed = (notice as? BatchNotice.Done)?.action?.buzzes() == true
    )
    val text = when (notice) {
        null -> ""
        is BatchNotice.Done -> doneText(notice)
        is BatchNotice.Partial ->
            stringResource(R.string.batch_partial, notice.done, notice.failed, notice.firstError.message())
        is BatchNotice.Failed -> notice.error.message()
        is BatchNotice.Unavailable ->
            stringResource(if (notice.offline) R.string.error_needs_connection else R.string.error_view_only_key)
    }
    ToastHost(
        message = notice?.let { shown ->
            val undo = (shown as? BatchNotice.Done)?.takeIf { it.changed.isNotEmpty() && it.action.inverse() != null }
            ToastMessage(shown.id, text, undo = undo?.let { { onEvent(BatchEvent.Undo(shown.id)) } })
        },
        onDismiss = { id -> onEvent(BatchEvent.DismissNotice(id)) },
        modifier = modifier
    )
}

/** One named item says what happened to it ("Completed: Call Sam"); several are counted. */
@Composable
private fun doneText(notice: BatchNotice.Done): String {
    val title = notice.title
    if (title == null || notice.count != 1) {
        val plural = if (notice.queued) R.plurals.batch_queued else R.plurals.batch_done
        return pluralStringResource(plural, notice.count, notice.count)
    }
    val done = namedDoneText(notice.action, title) ?: stringResource(R.string.toast_updated, title)
    return if (notice.queued) stringResource(R.string.toast_not_sent_yet, done) else done
}
