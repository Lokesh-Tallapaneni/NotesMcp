package app.notesmcp.android.ui.feature.item

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.model.ItemDetail
import app.notesmcp.android.ui.common.ChoiceButton
import app.notesmcp.android.ui.common.DueChoices
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.PriorityChoices
import app.notesmcp.android.ui.common.SheetTitle
import app.notesmcp.android.ui.common.SnoozeTimeChoices
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ConfirmDialog
import app.notesmcp.android.ui.designsystem.components.MenuGroupTitle
import app.notesmcp.android.ui.designsystem.components.MenuItem
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import java.time.Instant
import java.time.ZoneId

/** Which action sheet is open; the sheets are drawn by the screen, outside the scrolling list. */
enum class ItemSheet {
    NONE,
    SNOOZE,
    MORE,
    DUE,

    /** Not a sheet: the item page opens the title for editing in place. */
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
            // An open task's Archive lives in More, so Complete, Due, Snooze and More fit one line.
            if (archiveIsAButton(detail)) {
                Guarded(localAvailable, explainLocal) {
                    val (label, action) = if (detail.archived) {
                        R.string.action_restore to ItemAction.Restore
                    } else {
                        R.string.action_archive to ItemAction.Archive
                    }
                    AppButton(stringResource(label), { run(action) }, enabled = localAvailable)
                }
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
        SnoozeTimeChoices(clock.now, clock.zone) { choose(ItemAction.Snooze(it)) }
    }
    BottomSheet(visible = sheet == ItemSheet.DUE, onDismiss = close) {
        DueChoices(
            clock.now,
            clock.zone,
            canClear = detail.dueAt != null,
            dueAt = detail.dueAt,
            choose = choose
        )
    }
    BottomSheet(visible = sheet == ItemSheet.MORE, onDismiss = close) {
        SheetTitle(stringResource(R.string.action_more))
        MoreEdit(detail, open, openLocal)
        MoreOrganise(detail, state, open, openLocal, choose) {
            // Refused for a provider's item, as the button is: the choice explains instead.
            if (state.providerItem) {
                close()
                explainReadOnly()
            } else {
                choose(ItemAction.Archive)
            }
        }
        if (detail.isTask) MoreSchedule(open)
    }
    BottomSheet(visible = sheet == ItemSheet.PRIORITY, onDismiss = close) {
        PriorityChoices(stringResource(R.string.item_priority), detail.priority, canClear = detail.priority != null) {
            choose(ItemAction.SetPriority(it, undo = ItemAction.SetPriority(detail.priority)))
        }
    }
    BottomSheet(visible = sheet == ItemSheet.PLAN, onDismiss = close) {
        // The current plan is marked, as Priority marks its level; Clear is an action, never marked.
        val plan = PlanChoice.of(detail, clock.now.atZone(clock.zone).toLocalDate())
        val planBack = ItemAction.SetPlan(detail.planDay, detail.planEvening)
        SheetTitle(stringResource(R.string.plan_title))
        ChoiceButton(stringResource(R.string.plan_today), plan == PlanChoice.TODAY) {
            choose(ItemAction.SetPlan("today", undo = planBack))
        }
        ChoiceButton(stringResource(R.string.plan_evening), plan == PlanChoice.EVENING) {
            choose(ItemAction.SetPlan("today", true, planBack))
        }
        ChoiceButton(stringResource(R.string.plan_tomorrow), plan == PlanChoice.TOMORROW) {
            choose(ItemAction.SetPlan("tomorrow", undo = planBack))
        }
        ChoiceButton(stringResource(R.string.plan_clear)) { choose(ItemAction.SetPlan(null, undo = planBack)) }
    }
    BottomSheet(visible = sheet == ItemSheet.REPEAT, onDismiss = close) {
        SheetTitle(stringResource(R.string.repeat_title))
        RepeatChoices(detail.repeatRule, detail.repeatLabel, keep = close) { choose(ItemAction.SetRepeat(it)) }
    }
}

/** The web's choices, the current one checked; a rule a source set that is not among them is shown checked too. */
@Composable
private fun RepeatChoices(rule: String?, label: String?, keep: () -> Unit, set: (String?) -> Unit) {
    val listed = RepeatChoice.entries.any { it.rule == rule }
    RepeatChoice.entries.forEach { repeat ->
        if (repeat == RepeatChoice.NONE && !listed) {
            ChoiceButton(label ?: rule.orEmpty(), selected = true, onClick = keep)
        }
        ChoiceButton(stringResource(repeat.label), repeat.rule == rule) { set(repeat.rule) }
    }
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
    choose: (ItemAction) -> Unit,
    archive: () -> Unit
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
    if (!archiveIsAButton(detail)) {
        MenuItem(stringResource(R.string.action_archive), R.drawable.ic_archive, { archive() })
    }
}

/** Archive (or Restore) is a button beside More except on an open task, whose row is already full. */
internal fun archiveIsAButton(detail: ItemDetail): Boolean = !detail.isTask || detail.done || detail.archived

/** Schedule: due date, the plan for a day, and repeating. One place for every "when". */
@Composable
private fun MoreSchedule(open: (ItemSheet) -> Unit) {
    MenuGroupTitle(stringResource(R.string.more_group_schedule))
    MenuItem(stringResource(R.string.due_title), R.drawable.ic_upcoming, { open(ItemSheet.DUE) })
    MenuItem(stringResource(R.string.more_plan), R.drawable.ic_today, { open(ItemSheet.PLAN) })
    MenuItem(stringResource(R.string.more_repeat), R.drawable.ic_repeat, { open(ItemSheet.REPEAT) })
}
