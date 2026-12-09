package app.notesmcp.android.ui.feature.item

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.ImeAction
import app.notesmcp.android.R
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.edit.PickDate
import app.notesmcp.android.domain.edit.PickedDue
import app.notesmcp.android.domain.edit.SnoozeChoice
import app.notesmcp.android.domain.edit.SnoozeChoices
import app.notesmcp.android.domain.model.ItemDetail
import app.notesmcp.android.domain.model.Priority
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.MentionSuggestions
import app.notesmcp.android.ui.common.dayText
import app.notesmcp.android.ui.common.label
import app.notesmcp.android.ui.common.snoozeChoiceText
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppDialog
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ConfirmDialog
import app.notesmcp.android.ui.designsystem.components.MenuGroupTitle
import app.notesmcp.android.ui.designsystem.components.MenuItem
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import java.time.Instant
import java.time.ZoneId

/** Which action sheet is open; the sheets are drawn by the screen, outside the scrolling list. */
enum class ItemSheet {
    NONE,
    SNOOZE,
    MORE,
    DUE,
    EDIT,
    PICK_LINK,
    PICK_WAITS,
    COMMENT,
    MOVE,
    TAG,
    PRIORITY,
    PLAN,
    REPEAT
}

/** When "now" is, and which zone the server's day is in, for the snooze and due-date choices. */
data class ClockContext(val now: Instant, val zone: ZoneId)

/**
 * Complete, Snooze, Archive and More for one item. While the phone is offline or the key cannot write, the
 * buttons stay visible but dimmed, and a tap explains why instead of doing nothing (spec section 8).
 */
@OptIn(ExperimentalLayoutApi::class)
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
        // Wraps instead of scrolling sideways, so at a large font More is on screen, not hidden past the edge.
        FlowRow(
            Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
            verticalArrangement = Arrangement.spacedBy(Spacing.sm)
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
        SnoozeChoices.offered(clock.now, clock.zone).forEach { choice ->
            ChoiceButton(snoozeChoiceText(choice, clock.now, clock.zone)) {
                choose(ItemAction.Snooze(SnoozeChoices.until(choice, clock.now, clock.zone)))
            }
        }
    }
    BottomSheet(visible = sheet == ItemSheet.DUE, onDismiss = close) {
        SheetTitle(stringResource(R.string.due_title))
        // A due date is a day: at its local midnight, as a typed "tomorrow" is.
        SnoozeChoice.entries.filter { it != SnoozeChoice.LATER_TODAY }.forEach { choice ->
            ChoiceButton(stringResource(choice.label())) {
                choose(ItemAction.SetDue(PickDate.dueAt(SnoozeChoices.day(choice, clock.now, clock.zone), clock.zone)))
            }
        }
        PickADate(clock) { picked -> choose(ItemAction.SetDue(PickDate.dueAt(picked.day, clock.zone, picked.time))) }
        if (detail.dueAt != null) ChoiceButton(stringResource(R.string.due_clear)) { choose(ItemAction.ClearDue) }
    }
    BottomSheet(visible = sheet == ItemSheet.MORE, onDismiss = close) {
        SheetTitle(stringResource(R.string.action_more))
        MoreEdit(detail, open, openLocal)
        MoreOrganise(detail, state, open, openLocal, choose)
        if (detail.isTask) MoreSchedule(open)
    }
    BottomSheet(visible = sheet == ItemSheet.PRIORITY, onDismiss = close) {
        SheetTitle(stringResource(R.string.item_priority))
        Priority.entries.forEach { level ->
            ChoiceButton(stringResource(level.labelRes()), selected = level == detail.priority) {
                choose(ItemAction.SetPriority(level))
            }
        }
    }
    BottomSheet(visible = sheet == ItemSheet.PLAN, onDismiss = close) {
        SheetTitle(stringResource(R.string.plan_title))
        ChoiceButton(stringResource(R.string.plan_today)) { choose(ItemAction.SetPlan("today")) }
        ChoiceButton(stringResource(R.string.plan_evening)) { choose(ItemAction.SetPlan("today", true)) }
        ChoiceButton(stringResource(R.string.plan_tomorrow)) { choose(ItemAction.SetPlan("tomorrow")) }
        ChoiceButton(stringResource(R.string.plan_clear)) { choose(ItemAction.SetPlan(null)) }
    }
    BottomSheet(visible = sheet == ItemSheet.REPEAT, onDismiss = close) {
        SheetTitle(stringResource(R.string.repeat_title))
        RepeatChoice.entries.forEach { repeat ->
            ChoiceButton(stringResource(repeat.label)) { choose(ItemAction.SetRepeat(repeat.rule)) }
        }
    }
    if (sheet == ItemSheet.EDIT) EditDialog(detail, close) { action -> choose(action) }
}

/** Edit: the words and the links between items. */
@Composable
private fun MoreEdit(detail: ItemDetail, open: (ItemSheet) -> Unit, openLocal: (ItemSheet) -> Unit) {
    MenuGroupTitle(stringResource(R.string.more_group_edit))
    MenuItem(stringResource(R.string.action_edit), R.drawable.ic_edit, { openLocal(ItemSheet.EDIT) })
    MenuItem(stringResource(R.string.item_add_link), R.drawable.ic_link, { open(ItemSheet.PICK_LINK) })
    if (detail.isTask) {
        MenuItem(stringResource(R.string.item_add_dependency), R.drawable.ic_waits_on, { open(ItemSheet.PICK_WAITS) })
    }
}

/** Organise: where the item lives, its tags, pin and priority. */
@Composable
private fun MoreOrganise(
    detail: ItemDetail,
    state: ItemActionsUiState,
    open: (ItemSheet) -> Unit,
    openLocal: (ItemSheet) -> Unit,
    choose: (ItemAction) -> Unit
) {
    MenuGroupTitle(stringResource(R.string.more_group_organise))
    MenuItem(stringResource(R.string.item_move), R.drawable.ic_projects, { openLocal(ItemSheet.MOVE) })
    MenuItem(stringResource(R.string.item_add_tag), R.drawable.ic_tags, { openLocal(ItemSheet.TAG) })
    MenuItem(
        stringResource(if (state.pinned) R.string.action_unpin else R.string.action_pin),
        R.drawable.ic_pin,
        { choose(if (state.pinned) ItemAction.Unpin else ItemAction.Pin) }
    )
    if (detail.isTask) {
        MenuItem(stringResource(R.string.more_priority), R.drawable.ic_priority, { open(ItemSheet.PRIORITY) })
    }
}

/** Schedule: due date, the plan for a day, and repeating. One place for every "when". */
@Composable
private fun MoreSchedule(open: (ItemSheet) -> Unit) {
    MenuGroupTitle(stringResource(R.string.more_group_schedule))
    MenuItem(stringResource(R.string.due_title), R.drawable.ic_upcoming, { open(ItemSheet.DUE) })
    MenuItem(stringResource(R.string.more_plan), R.drawable.ic_today, { open(ItemSheet.PLAN) })
    MenuItem(stringResource(R.string.more_repeat), R.drawable.ic_repeat, { open(ItemSheet.REPEAT) })
}

/** A date typed in quick-add words ("fri", "tomorrow", "next week", "2026-12-04"), shown as the day it means. */
@Composable
private fun PickADate(clock: ClockContext, onPick: (PickedDue) -> Unit) {
    var text by rememberSaveable { mutableStateOf("") }
    val today = clock.now.atZone(clock.zone).toLocalDate()
    val picked = PickDate.whenOf(text, today)
    val day = picked?.day
    AppTextField(
        text,
        { text = it },
        label = stringResource(R.string.due_pick),
        placeholder = stringResource(R.string.due_pick_hint),
        error = if (text.isNotBlank() && day == null) stringResource(R.string.due_pick_unknown) else null,
        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
        keyboardActions = KeyboardActions(onDone = { picked?.let(onPick) })
    )
    if (picked != null && day != null) {
        AppButton(
            stringResource(R.string.due_pick_set, dayText(day) + (picked.time?.let { " $it" } ?: "")),
            { onPick(picked) },
            Modifier.fillMaxWidth(),
            style = ButtonStyle.PRIMARY,
            fillWidth = true
        )
    }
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
            MentionSuggestions(body, detail.projectId) { body = it }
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

/** One option in a choice sheet: a left-aligned row like a menu's, the current value checked. */
@Composable
private fun ChoiceButton(label: String, selected: Boolean = false, onClick: () -> Unit) {
    MenuItem(label, null, onClick, selected = selected)
}
