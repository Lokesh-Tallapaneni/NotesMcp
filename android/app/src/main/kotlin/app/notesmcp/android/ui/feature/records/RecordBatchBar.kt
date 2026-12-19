package app.notesmcp.android.ui.feature.records

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.clearAndSetSemantics
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.RecordTypeDefinition
import app.notesmcp.android.domain.record.RecordBatchAction
import app.notesmcp.android.ui.common.SheetTitle
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ConfirmDialog
import app.notesmcp.android.ui.designsystem.components.ToastHost
import app.notesmcp.android.ui.designsystem.components.ToastMessage
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/**
 * The table's controls while records are picked: [controls] keep their place (drawn invisible, so the list stays
 * where it is) and the batch bar is drawn over them; touches on the hidden controls go nowhere.
 */
@Composable
fun RecordSelectionArea(
    state: RecordBatchState,
    batch: RecordBatchViewModel,
    definition: RecordTypeDefinition?,
    controls: @Composable () -> Unit
) {
    Box(Modifier.fillMaxWidth()) {
        val hidden = if (state.selecting) Modifier.alpha(0f).clearAndSetSemantics {} else Modifier
        Box(hidden) { controls() }
        if (state.selecting) {
            Box(
                Modifier.matchParentSize().pointerInput(Unit) {
                    awaitPointerEventScope { while (true) awaitPointerEvent() }
                }
            )
            RecordBatchBar(state, batch, definition?.let { { batch.openSetField(it) } })
        }
    }
}

/** How many records are picked and what can be done to them; wraps rather than scrolls at a large font. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun RecordBatchBar(state: RecordBatchState, batch: RecordBatchViewModel, onSetField: (() -> Unit)?) {
    Row(
        Modifier.fillMaxWidth().background(AppTheme.colors.bg).padding(horizontal = Spacing.lg),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
        verticalAlignment = Alignment.CenterVertically
    ) {
        AppText(
            pluralStringResource(R.plurals.batch_selected, state.selected.size, state.selected.size),
            style = AppTheme.type.bodyStrong,
            maxLines = 1
        )
        FlowRow(
            Modifier.weight(1f).padding(vertical = Spacing.xs),
            horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
            verticalArrangement = Arrangement.spacedBy(Spacing.xs)
        ) {
            onSetField?.let { AppButton(stringResource(R.string.record_batch_set_field), it, enabled = !state.busy) }
            AppButton(
                stringResource(R.string.action_archive),
                { batch.run(RecordBatchAction.Archive) },
                enabled = !state.busy,
                loading = state.busy
            )
            AppButton(stringResource(R.string.action_delete), batch::askDelete, enabled = !state.busy)
            AppButton(stringResource(R.string.action_cancel), batch::clear, style = ButtonStyle.QUIET)
        }
    }
}

/** The Set field sheet: which field, then the form's own input for its kind; empty clears it. */
@Composable
fun RecordSetFieldSheet(state: RecordBatchState, definition: RecordTypeDefinition, batch: RecordBatchViewModel) {
    val setting = state.setting
    BottomSheet(visible = setting != null, onDismiss = batch::closeSetField) {
        if (setting == null) return@BottomSheet
        val count = state.selected.size
        SheetTitle(pluralStringResource(R.plurals.record_batch_set_title, count, count))
        val fields = RecordBatchViewModel.settable(definition)
        ChipChoice(fields.map { it.name }, setting.field.name, { fieldLabel(it) }) { name ->
            fields.firstOrNull { it.name == name }?.let(batch::choose)
        }
        val form = FormHandle(setting.matches, batch::edit, batch::search, state.zone)
        FieldEditor(setting.field, listOf(setting.field.name), setting.inputs[setting.field.name], form, null)
        AppText(stringResource(R.string.record_batch_clear_hint), color = AppTheme.colors.ink2)
        AppButton(
            pluralStringResource(R.plurals.record_batch_set_go, count, count),
            batch::applySetField,
            Modifier.fillMaxWidth(),
            style = ButtonStyle.PRIMARY,
            fillWidth = true
        )
    }
}

/** A delete is never one tap: it asks first and names the count. */
@Composable
fun RecordDeleteConfirm(state: RecordBatchState, batch: RecordBatchViewModel) {
    if (!state.confirmingDelete) return
    val count = state.selected.size
    ConfirmDialog(
        title = pluralStringResource(R.plurals.record_batch_delete_title, count, count),
        message = stringResource(R.string.record_batch_delete_message),
        confirmLabel = pluralStringResource(R.plurals.record_batch_delete_go, count, count),
        onConfirm = { batch.run(RecordBatchAction.Delete) },
        onDismiss = batch::cancelDelete,
        cancelLabel = stringResource(R.string.action_cancel),
        danger = true
    )
}

/** The toast after a batch: the action and the record or the count, what was refused, and Undo. */
@Composable
fun RecordBatchToast(state: RecordBatchState, batch: RecordBatchViewModel, modifier: Modifier = Modifier) {
    val notice = state.notice
    val text = when (notice) {
        null -> ""
        is RecordBatchNotice.Failed -> notice.error.message()
        is RecordBatchNotice.Nothing -> stringResource(R.string.record_batch_nothing)
        is RecordBatchNotice.Done -> doneText(notice)
    }
    ToastHost(
        message = notice?.let { shown ->
            val undo = (shown as? RecordBatchNotice.Done)?.takeIf { it.canUndo }
            ToastMessage(shown.id, text, undo = undo?.let { { batch.undo(shown.id) } })
        },
        onDismiss = batch::dismiss,
        modifier = modifier
    )
}

@Composable
private fun doneText(notice: RecordBatchNotice.Done): String {
    if (notice.count == 0) return stringResource(R.string.record_batch_none, notice.refusal.orEmpty())
    val title = notice.title?.takeIf { notice.refused == 0 }
    val said = if (title != null) oneText(notice, title) else countText(notice)
    if (notice.refused == 0) return said
    return said + pluralStringResource(R.plurals.record_batch_refused, notice.refused, notice.refused)
}

/** The value a set field wrote, as the toast says it: Yes or No for a yes/no field, else as it was typed. */
@Composable
private fun shownValue(notice: RecordBatchNotice.Done): String =
    when ((notice.action as? RecordBatchAction.SetField)?.value as? Boolean) {
        true -> stringResource(R.string.record_yes)
        false -> stringResource(R.string.record_no)
        null -> notice.shown.orEmpty()
    }

/** One record changed: the action and the record's title. */
@Composable
private fun oneText(notice: RecordBatchNotice.Done, title: String): String {
    val field = notice.fieldName?.let(::fieldLabel).orEmpty()
    return when (notice.action) {
        is RecordBatchAction.SetField -> if (notice.action.value == null) {
            stringResource(R.string.record_batch_cleared_one, field, title)
        } else {
            stringResource(R.string.record_batch_set_one, field, shownValue(notice), title)
        }
        RecordBatchAction.Archive -> stringResource(R.string.record_batch_archived_one, title)
        RecordBatchAction.Restore -> stringResource(R.string.record_batch_restored_one, title)
        RecordBatchAction.Delete -> stringResource(R.string.record_batch_deleted_one, title)
    }
}

/** Several records changed: the action and how many. */
@Composable
private fun countText(notice: RecordBatchNotice.Done): String {
    val field = notice.fieldName?.let(::fieldLabel).orEmpty()
    val count = notice.count
    return when (notice.action) {
        is RecordBatchAction.SetField -> if (notice.action.value == null) {
            pluralStringResource(R.plurals.record_batch_cleared, count, count, field)
        } else {
            pluralStringResource(R.plurals.record_batch_set, count, count, field, shownValue(notice))
        }
        RecordBatchAction.Archive -> pluralStringResource(R.plurals.record_batch_archived, count, count)
        RecordBatchAction.Restore -> pluralStringResource(R.plurals.record_batch_restored, count, count)
        RecordBatchAction.Delete -> pluralStringResource(R.plurals.record_batch_deleted, count, count)
    }
}
