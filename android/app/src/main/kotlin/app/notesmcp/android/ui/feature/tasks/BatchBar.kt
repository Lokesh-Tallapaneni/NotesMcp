package app.notesmcp.android.ui.feature.tasks

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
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
import app.notesmcp.android.domain.model.ProjectSummary
import app.notesmcp.android.domain.project.ProjectTree
import app.notesmcp.android.ui.common.AssigneeDialog
import app.notesmcp.android.ui.common.ChoiceButton
import app.notesmcp.android.ui.common.CompleteHaptic
import app.notesmcp.android.ui.common.DueChoices
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.HeaderIconButton
import app.notesmcp.android.ui.common.LocalRecentProjects
import app.notesmcp.android.ui.common.LocalServerZone
import app.notesmcp.android.ui.common.ProjectPicker
import app.notesmcp.android.ui.common.SheetTitle
import app.notesmcp.android.ui.common.buzzes
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.common.namedDoneText
import app.notesmcp.android.ui.common.snoozeChoiceText
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.MenuItem
import app.notesmcp.android.ui.designsystem.components.ToastHost
import app.notesmcp.android.ui.designsystem.components.ToastMessage
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.feature.item.ClockContext
import app.notesmcp.android.ui.feature.item.labelRes
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId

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
enum class BatchSheet { NONE, SNOOZE, PRIORITY, ASSIGN, DUE, MOVE, MORE }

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

/**
 * What is selected and what can be done to it, on one line so it fits over the shortest header it replaces (a
 * contextual bar, as Android's own apps draw one): clear, the count, the three most used actions as icons, and More
 * for the rest, Select all first.
 */
@Composable
fun BatchBar(
    state: BatchUiState,
    onEvent: (BatchEvent) -> Unit,
    onOpenSheet: (BatchSheet) -> Unit,
    modifier: Modifier = Modifier
) {
    Row(
        modifier.fillMaxWidth().background(AppTheme.colors.bg).padding(horizontal = Spacing.sm),
        horizontalArrangement = Arrangement.spacedBy(Spacing.xs),
        verticalAlignment = Alignment.CenterVertically
    ) {
        HeaderIconButton(R.drawable.ic_close, stringResource(R.string.batch_clear), {
            onEvent(BatchEvent.ClearSelection)
        })
        AppText(
            pluralStringResource(R.plurals.batch_selected, state.selected.size, state.selected.size),
            Modifier.weight(1f),
            style = AppTheme.type.bodyStrong,
            maxLines = 1
        )
        BarActions(state, onEvent, onOpenSheet)
    }
}

/** Complete, Set due and Move as icons, then More; dimmed and still while a change is being sent. */
@Composable
private fun BarActions(state: BatchUiState, onEvent: (BatchEvent) -> Unit, onOpenSheet: (BatchSheet) -> Unit) {
    val available = state.canWrite && state.online
    val queueAvailable = state.canWrite
    val explain = { onEvent(BatchEvent.TappedUnavailable) }
    val idle = { act: () -> Unit -> { if (!state.busy) act() } }
    Row(Modifier.alpha(if (state.busy) BUSY_ALPHA else 1f), verticalAlignment = Alignment.CenterVertically) {
        Guarded(queueAvailable, explain) {
            HeaderIconButton(
                R.drawable.ic_check,
                stringResource(R.string.action_complete),
                idle {
                    onEvent(BatchEvent.RunOnSelection(ItemAction.Complete()))
                }
            )
        }
        Guarded(queueAvailable, explain) {
            HeaderIconButton(
                R.drawable.ic_upcoming,
                stringResource(R.string.batch_due),
                idle {
                    onOpenSheet(BatchSheet.DUE)
                }
            )
        }
        Guarded(available, explain) {
            HeaderIconButton(
                R.drawable.ic_projects,
                stringResource(R.string.batch_move),
                idle {
                    onOpenSheet(BatchSheet.MOVE)
                }
            )
        }
        HeaderIconButton(R.drawable.ic_more, stringResource(R.string.batch_more), idle { onOpenSheet(BatchSheet.MORE) })
    }
}

/**
 * The sheets the bar opens. [allIds] are the selectable rows the screen shows, for Select all; [projects] feed Move,
 * named by path. [open] switches sheets (More opens the others) and closes them with [BatchSheet.NONE].
 */
@Composable
fun BatchSheets(
    sheet: BatchSheet,
    clock: ClockContext,
    open: (BatchSheet) -> Unit,
    onEvent: (BatchEvent) -> Unit,
    state: BatchUiState = BatchUiState(),
    projects: List<ProjectSummary> = emptyList(),
    allIds: List<String> = emptyList()
) {
    val close = { open(BatchSheet.NONE) }
    val run = { action: ItemAction ->
        close()
        onEvent(BatchEvent.RunOnSelection(action))
    }
    MoreSheet(sheet == BatchSheet.MORE, state, allIds, open, onEvent)
    MoveSheet(sheet == BatchSheet.MOVE, projects, close, onEvent)
    BottomSheet(visible = sheet == BatchSheet.DUE, onDismiss = close) {
        DueChoices(clock.now, clock.zone, canClear = true, choose = run)
    }
    BottomSheet(visible = sheet == BatchSheet.SNOOZE, onDismiss = close) {
        SheetTitle(stringResource(R.string.snooze_title))
        SnoozeChoices.offered(clock.now, clock.zone).forEach { choice ->
            ChoiceButton(snoozeChoiceText(choice, clock.now, clock.zone)) {
                run(ItemAction.Snooze(SnoozeChoices.until(choice, clock.now, clock.zone)))
            }
        }
    }
    if (sheet == BatchSheet.ASSIGN) {
        AssigneeDialog(stringResource(R.string.batch_assign_title), null, null, {
            run(ItemAction.SetAssignee(it))
        }, close)
    }
    BottomSheet(visible = sheet == BatchSheet.PRIORITY, onDismiss = close) {
        SheetTitle(stringResource(R.string.batch_priority))
        Priority.entries.forEach { level ->
            ChoiceButton(stringResource(level.labelRes())) { run(ItemAction.SetPriority(level)) }
        }
    }
}

/** Everything the bar has no room for: Select all first, then the actions used less often. */
@Composable
private fun MoreSheet(
    visible: Boolean,
    state: BatchUiState,
    allIds: List<String>,
    open: (BatchSheet) -> Unit,
    onEvent: (BatchEvent) -> Unit
) {
    val available = state.canWrite && state.online
    val explain = { onEvent(BatchEvent.TappedUnavailable) }
    BottomSheet(visible = visible, onDismiss = { open(BatchSheet.NONE) }) {
        SheetTitle(stringResource(R.string.batch_more))
        if (allIds.any { it !in state.selected }) {
            MenuItem(stringResource(R.string.batch_select_all, allIds.size), R.drawable.ic_check, {
                open(BatchSheet.NONE)
                onEvent(BatchEvent.SelectAll(allIds))
            })
        }
        Guarded(state.canWrite, explain) {
            MenuItem(stringResource(R.string.action_snooze), R.drawable.ic_today, { open(BatchSheet.SNOOZE) })
        }
        Guarded(available, explain) {
            MenuItem(stringResource(R.string.batch_priority), R.drawable.ic_priority, { open(BatchSheet.PRIORITY) })
        }
        Guarded(available, explain) {
            MenuItem(stringResource(R.string.batch_assign), R.drawable.ic_person, { open(BatchSheet.ASSIGN) })
        }
        Guarded(available, explain) {
            MenuItem(stringResource(R.string.action_archive), R.drawable.ic_archive, {
                open(BatchSheet.NONE)
                onEvent(BatchEvent.RunOnSelection(ItemAction.Archive))
            })
        }
    }
}

/** Move to a project by its full path, with recent projects first, or out of any project; the toast names the path. */
@Composable
private fun MoveSheet(
    visible: Boolean,
    projects: List<ProjectSummary>,
    close: () -> Unit,
    onEvent: (BatchEvent) -> Unit
) {
    val recent = LocalRecentProjects.current
    val nodes = ProjectTree.ordered(projects)
    ProjectPicker(
        visible = visible,
        title = stringResource(R.string.batch_move),
        nodes = nodes,
        recentIds = recent.ids,
        onPick = { id ->
            id?.let(recent.picked)
            close()
            val path = nodes.firstOrNull { it.project.id == id }?.path
            onEvent(BatchEvent.RunOnSelection(ItemAction.MoveToProject(id), target = path))
        },
        onDismiss = close,
        noneLabel = stringResource(R.string.item_no_project)
    )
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
    if (title == null || notice.count != 1) return countedText(notice)
    val done = listText(notice.action, notice.target, title)
        ?: namedDoneText(notice.action, title)
        ?: stringResource(R.string.toast_updated, title)
    return if (notice.queued) stringResource(R.string.toast_not_sent_yet, done) else done
}

/** Several items: the same words as the web ("Moved 3 items to Data / API"), or a plain count. */
@Composable
private fun countedText(notice: BatchNotice.Done): String {
    val n = notice.count
    val action = notice.action
    return when {
        notice.queued -> pluralStringResource(R.plurals.batch_queued, n, n)
        action is ItemAction.MoveToProject && action.projectId == null ->
            pluralStringResource(R.plurals.batch_moved_out, n, n)
        action is ItemAction.MoveToProject && notice.target != null ->
            pluralStringResource(R.plurals.batch_moved, n, n, notice.target)
        action is ItemAction.SetDue -> pluralStringResource(R.plurals.batch_due_set, n, n)
        action is ItemAction.ClearDue -> pluralStringResource(R.plurals.batch_due_cleared, n, n)
        else -> pluralStringResource(R.plurals.batch_done, n, n)
    }
}

/** "Due today" and "Due tomorrow" say the day, as the web's row buttons do; any other day is "Due date set". */
private fun dueSetText(due: String, zone: ZoneId): Int {
    val day = OffsetDateTime.parse(due).atZoneSameInstant(zone).toLocalDate()
    val today = LocalDate.now(zone)
    return when (day) {
        today -> R.string.toast_due_today
        today.plusDays(1) -> R.string.toast_due_tomorrow
        else -> R.string.toast_due_set
    }
}

/**
 * Changes made from a list name the item, as the web does ("Due date set: Pay rent"); the item page keeps its short
 * wording for them, since the item is already on screen there.
 */
@Composable
private fun listText(action: ItemAction, target: String?, title: String): String? = when {
    action is ItemAction.MoveToProject && action.projectId == null -> stringResource(R.string.toast_moved_out, title)
    action is ItemAction.MoveToProject && target != null -> stringResource(R.string.toast_moved_to, target, title)
    action is ItemAction.SetDue -> stringResource(
        dueSetText(
            action.due,
            LocalServerZone.current ?: ZoneId.systemDefault()
        ),
        title
    )
    action is ItemAction.ClearDue -> stringResource(R.string.toast_due_cleared, title)
    else -> null
}

private const val BUSY_ALPHA = 0.4f
