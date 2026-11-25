package app.notesmcp.android.ui.feature.item

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.edit.SnoozeChoice
import app.notesmcp.android.domain.edit.SnoozeChoices
import app.notesmcp.android.domain.model.ItemDetail
import app.notesmcp.android.domain.model.Priority
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppDialog
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ConfirmDialog
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import java.time.Instant
import java.time.ZoneId

/** Which action sheet is open; the sheets are drawn by the screen, outside the scrolling list. */
enum class ItemSheet { NONE, SNOOZE, MORE, DUE, EDIT, PICK_LINK, PICK_WAITS, COMMENT, MOVE, TAG }

/** When "now" is, and which zone the server's day is in, for the snooze and due-date choices. */
data class ClockContext(val now: Instant, val zone: ZoneId)

/**
 * Complete, Snooze, Archive and More for one item. While the phone is offline or the key cannot write, the
 * buttons stay visible but dimmed, and a tap explains why instead of doing nothing (spec section 8).
 */
@Composable
fun ItemActionBar(
    detail: ItemDetail,
    state: ItemActionsUiState,
    onEvent: (ItemActionsEvent) -> Unit,
    onOpenSheet: (ItemSheet) -> Unit,
    modifier: Modifier = Modifier
) {
    val available = state.canWrite && state.online && !state.busy
    // Complete, reopen, snooze and the due date wait in the queue when offline.
    val queueAvailable = state.canQueue
    // Archive, snooze and edits are refused for a provider's item, so they are dimmed and explain why.
    val localAvailable = available && !state.providerItem
    val explainLocal = {
        onEvent(if (available) ItemActionsEvent.TappedReadOnly else ItemActionsEvent.TappedUnavailable)
    }
    val run = { action: ItemAction -> onEvent(ItemActionsEvent.Run(action)) }
    Column(modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm)) {
        Row(
            Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(Spacing.sm)
        ) {
            if (detail.isTask) {
                val buttons = ButtonsState(queueAvailable, queueAvailable && !state.providerItem, state.busy)
                TaskButtons(detail, buttons, onEvent, explainLocal, run, { onOpenSheet(ItemSheet.DUE) }) {
                    onOpenSheet(ItemSheet.SNOOZE)
                }
            }
            Guarded(localAvailable, explainLocal) {
                val (label, action) = if (detail.archived) {
                    R.string.action_restore to ItemAction.Restore
                } else {
                    R.string.action_archive to ItemAction.Archive
                }
                AppButton(stringResource(label), { run(action) }, enabled = localAvailable)
            }
            Guarded(available, { onEvent(ItemActionsEvent.TappedUnavailable) }) {
                AppButton(stringResource(R.string.action_more), { onOpenSheet(ItemSheet.MORE) }, enabled = available)
            }
        }
    }
}

/** The sheets and the confirmation behind the action bar. Drawn by the screen so they cover all of it. */
@Composable
fun ItemActionSheets(
    detail: ItemDetail,
    state: ItemActionsUiState,
    clock: ClockContext,
    sheet: ItemSheet,
    open: (ItemSheet) -> Unit,
    onEvent: (ItemActionsEvent) -> Unit
) {
    ActionSheets(detail, state, clock, sheet, open, { onEvent(ItemActionsEvent.TappedReadOnly) }) { action ->
        onEvent(ItemActionsEvent.Run(action))
    }
    if (state.forceCompleteOffered) {
        ConfirmDialog(
            title = stringResource(R.string.force_complete_title),
            message = stringResource(R.string.force_complete_message),
            confirmLabel = stringResource(R.string.force_complete_confirm),
            onConfirm = { onEvent(ItemActionsEvent.ForceComplete) },
            onDismiss = { onEvent(ItemActionsEvent.DismissForce) },
            cancelLabel = stringResource(R.string.action_cancel)
        )
    }
}

private data class ButtonsState(val available: Boolean, val localAvailable: Boolean, val busy: Boolean)

@Composable
private fun TaskButtons(
    detail: ItemDetail,
    buttons: ButtonsState,
    onEvent: (ItemActionsEvent) -> Unit,
    explainLocal: () -> Unit,
    run: (ItemAction) -> Unit,
    openDue: () -> Unit,
    openSnooze: () -> Unit
) {
    val available = buttons.available
    val busy = buttons.busy
    Guarded(available, { onEvent(ItemActionsEvent.TappedUnavailable) }) {
        if (detail.done) {
            AppButton(stringResource(R.string.action_reopen), { run(ItemAction.Reopen) }, enabled = available)
        } else {
            AppButton(
                stringResource(R.string.action_complete),
                { run(ItemAction.Complete()) },
                style = ButtonStyle.PRIMARY,
                enabled = available,
                loading = busy
            )
        }
    }
    if (detail.done) return
    Guarded(available, { onEvent(ItemActionsEvent.TappedUnavailable) }) {
        AppButton(stringResource(R.string.action_due), openDue, enabled = available)
    }
    val localAvailable = buttons.localAvailable
    Guarded(localAvailable, explainLocal) {
        if (detail.snoozedUntil != null) {
            AppButton(stringResource(R.string.action_unsnooze), { run(ItemAction.Unsnooze) }, enabled = localAvailable)
        } else {
            AppButton(stringResource(R.string.action_snooze), openSnooze, enabled = localAvailable)
        }
    }
}

@Composable
private fun ActionSheets(
    detail: ItemDetail,
    state: ItemActionsUiState,
    clock: ClockContext,
    sheet: ItemSheet,
    open: (ItemSheet) -> Unit,
    explainReadOnly: () -> Unit,
    run: (ItemAction) -> Unit
) {
    val close = { open(ItemSheet.NONE) }
    // A provider's item cannot be edited, moved or tagged here: the choice explains that instead of opening.
    val openLocal = { next: ItemSheet ->
        if (state.providerItem) {
            close()
            explainReadOnly()
        } else {
            open(next)
        }
    }
    val choose = { action: ItemAction ->
        close()
        run(action)
    }
    BottomSheet(visible = sheet == ItemSheet.SNOOZE, onDismiss = close) {
        SheetTitle(stringResource(R.string.snooze_title))
        SnoozeChoice.entries.forEach { choice ->
            ChoiceButton(stringResource(choice.label())) {
                choose(ItemAction.Snooze(SnoozeChoices.until(choice, clock.now, clock.zone)))
            }
        }
    }
    BottomSheet(visible = sheet == ItemSheet.DUE, onDismiss = close) {
        SheetTitle(stringResource(R.string.due_title))
        SnoozeChoice.entries.filter { it != SnoozeChoice.LATER_TODAY }.forEach { choice ->
            ChoiceButton(stringResource(choice.label())) {
                choose(ItemAction.SetDue(SnoozeChoices.until(choice, clock.now, clock.zone)))
            }
        }
        if (detail.dueAt != null) ChoiceButton(stringResource(R.string.due_clear)) { choose(ItemAction.ClearDue) }
    }
    BottomSheet(visible = sheet == ItemSheet.MORE, onDismiss = close) {
        SheetTitle(stringResource(R.string.action_more))
        ChoiceButton(stringResource(R.string.action_edit)) { openLocal(ItemSheet.EDIT) }
        ChoiceButton(stringResource(R.string.item_add_link)) { open(ItemSheet.PICK_LINK) }
        ChoiceButton(stringResource(R.string.item_move)) { openLocal(ItemSheet.MOVE) }
        ChoiceButton(stringResource(R.string.item_add_tag)) { openLocal(ItemSheet.TAG) }
        if (detail.isTask) ChoiceButton(stringResource(R.string.item_add_dependency)) { open(ItemSheet.PICK_WAITS) }
        ChoiceButton(stringResource(if (state.pinned) R.string.action_unpin else R.string.action_pin)) {
            choose(if (state.pinned) ItemAction.Unpin else ItemAction.Pin)
        }
        if (detail.isTask) {
            ChoiceButton(stringResource(R.string.due_title)) { open(ItemSheet.DUE) }
            ChoiceButton(stringResource(R.string.plan_today)) { choose(ItemAction.SetPlan("today")) }
            ChoiceButton(stringResource(R.string.plan_evening)) { choose(ItemAction.SetPlan("today", true)) }
            ChoiceButton(stringResource(R.string.plan_tomorrow)) { choose(ItemAction.SetPlan("tomorrow")) }
            ChoiceButton(stringResource(R.string.plan_clear)) { choose(ItemAction.SetPlan("none")) }
            RepeatChoice.entries.forEach { repeat ->
                ChoiceButton(stringResource(repeat.label)) { choose(ItemAction.SetRepeat(repeat.rule)) }
            }
            Priority.entries.forEach { level ->
                ChoiceButton(stringResource(R.string.priority_set, stringResource(level.labelRes()))) {
                    choose(ItemAction.SetPriority(level))
                }
            }
        }
    }
    if (sheet == ItemSheet.EDIT) EditDialog(detail, close) { action -> choose(action) }
}

@Composable
private fun EditDialog(detail: ItemDetail, onClose: () -> Unit, onSave: (ItemAction) -> Unit) {
    var title by rememberSaveable(detail.id) { mutableStateOf(detail.title) }
    var body by rememberSaveable(detail.id) { mutableStateOf(detail.body) }
    AppDialog(stringResource(R.string.action_edit), onClose) {
        AppTextField(title, { title = it }, label = stringResource(R.string.edit_title_label))
        if (detail.bodyTruncated) {
            AppText(stringResource(R.string.edit_body_truncated), style = AppTheme.type.secondary)
        } else {
            AppTextField(body, { body = it }, label = stringResource(R.string.edit_body_label), singleLine = false)
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(Spacing.sm)) {
            AppButton(stringResource(R.string.action_cancel), onClose, style = ButtonStyle.QUIET)
            AppButton(
                stringResource(R.string.action_save),
                { onSave(editFor(detail, title, body)) },
                style = ButtonStyle.PRIMARY,
                enabled = title.isNotBlank() && (title != detail.title || body != detail.body)
            )
        }
    }
}

/** Only what changed is sent; a changed title and body travel together so neither is dropped. */
internal fun editFor(detail: ItemDetail, title: String, body: String): ItemAction {
    val bodyChanged = body != detail.body && !detail.bodyTruncated
    val titleChanged = title != detail.title
    return when {
        bodyChanged && titleChanged -> ItemAction.EditTitleAndBody(title, body, detail.updatedAt)
        bodyChanged -> ItemAction.EditBody(body, detail.updatedAt)
        else -> ItemAction.Rename(title, detail.updatedAt)
    }
}

@Composable
private fun SheetTitle(text: String) {
    AppText(text, style = AppTheme.type.dialogTitle, modifier = Modifier.padding(bottom = Spacing.sm))
}

@Composable
private fun ChoiceButton(label: String, onClick: () -> Unit) {
    AppButton(label, onClick, Modifier.fillMaxWidth(), style = ButtonStyle.QUIET, fillWidth = true)
}

private fun SnoozeChoice.label(): Int = when (this) {
    SnoozeChoice.LATER_TODAY -> R.string.snooze_later_today
    SnoozeChoice.TOMORROW -> R.string.snooze_tomorrow
    SnoozeChoice.WEEKEND -> R.string.snooze_weekend
    SnoozeChoice.NEXT_WEEK -> R.string.snooze_next_week
}
