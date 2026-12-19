package app.notesmcp.android.ui.feature.tasks

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.data.outbox.isLocalRef
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.model.ProjectSummary
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.ui.common.LocalOpenItem
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SwipeableTaskRow
import app.notesmcp.android.ui.common.toRowContent
import app.notesmcp.android.ui.designsystem.components.FlatListRow
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.feature.item.ClockContext

/** Row selection on a task list: the batch state, what to do with it, and how to open its sheets. */
class RowSelection(val state: BatchUiState, val onEvent: (BatchEvent) -> Unit, val openSheet: (BatchSheet) -> Unit)

/** What a list needs to let its rows be selected: who runs the changes, the clock for dates, projects for Move. */
class TaskSelecting(val batch: BatchActionsViewModel, val clock: () -> ClockContext, val projects: List<ProjectSummary>)

/** The rows a selection may hold: tasks the server knows (one still being sent has no id there yet). */
fun selectableIds(tasks: List<TaskSummary>): List<String> = tasks.map { it.id }.filterNot(::isLocalRef)

/**
 * A task row that behaves the same on every task list: tap opens it (or adds it while selecting), long press
 * selects, a swipe runs the action set for that side and the circle completes it. Without [selection] it only opens.
 */
@Composable
fun SelectableTaskRow(
    task: TaskSummary,
    selection: RowSelection?,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier,
    showTags: Boolean = true,
    showDue: Boolean = true,
    showProject: Boolean = true
) {
    val id = task.id
    val selectable = selection != null && selection.state.canWrite && !isLocalRef(id)
    val selecting = selection?.state?.selecting == true
    val actable = selectable && !selecting && selection?.state?.busy != true
    val run = { action: ItemAction -> selection?.onEvent(BatchEvent.RunOn(id, action, task.title)) }
    // Every task list draws the flat row (one node), so a task looks the same on Tasks, Today, Inbox and Upcoming.
    SwipeableTaskRow(enabled = actable, run = { run(it) }, dueAt = task.dueAt) {
        FlatListRow(
            task.toRowContent(showTags = showTags, showDue = showDue, showProject = showProject),
            onClick = { if (selectable && selecting) selection?.onEvent(BatchEvent.Toggle(id)) else onOpen(id) },
            modifier = modifier.padding(horizontal = Spacing.md),
            onLongClick = if (selectable) {
                { selection?.onEvent(BatchEvent.Toggle(id)) }
            } else {
                null
            },
            selected = selection != null && id in selection.state.selected || id == LocalOpenItem.current,
            onComplete = if (actable) {
                { run(ItemAction.Complete()) }
            } else {
                null
            },
            completeLane = selectable
        )
    }
}

/**
 * Whether a batch changed something the list does not show yet, so it is read again: a partial batch changed some
 * items too. An online write leaves no pending row for a screen to lay over its rows (Upcoming's due groups).
 */
internal fun BatchNotice.changedTheList(): Boolean = this is BatchNotice.Done || this is BatchNotice.Partial

/**
 * Selection for a list screen: the selection bar's sheets, its toast at the bottom, Back to clear, and [onChanged]
 * after a change so the list reads the server again. [allIds] are the rows Select all takes.
 */
@Composable
fun TaskSelectionHost(
    selecting: TaskSelecting,
    allIds: List<String>,
    onChanged: () -> Unit,
    modifier: Modifier = Modifier,
    content: @Composable (RowSelection) -> Unit
) {
    val batch = selecting.batch
    val state by batch.state.collectAsStateWithLifecycle()
    var sheet by rememberSaveable { mutableStateOf(BatchSheet.NONE) }
    ClearSelectionWhenRowsChange(Unit, batch::onEvent)
    val changed = rememberUpdatedState(onChanged)
    LaunchedEffect(state.notice?.id) { if (state.notice?.changedTheList() == true) changed.value() }
    Box(modifier.fillMaxSize()) {
        content(RowSelection(state, batch::onEvent) { sheet = it })
        BatchToast(state.notice, batch::onEvent, Modifier.align(Alignment.BottomCenter))
    }
    BatchSheets(sheet, selecting.clock(), { sheet = it }, batch::onEvent, state, selecting.projects, allIds)
    // Last, so Back clears a selection before any handler the list registered.
    ClearSelectionOnBack(state, batch::onEvent)
}

/** [TaskSelectionHost] for a [ResourceViewModel] screen whose value holds task rows; plain when [selecting] is null. */
@Composable
fun <D> WithTaskSelection(
    selecting: TaskSelecting?,
    viewModel: ResourceViewModel<D>,
    tasksOf: (D) -> List<TaskSummary>,
    modifier: Modifier = Modifier,
    content: @Composable (RowSelection?) -> Unit
) {
    if (selecting == null) {
        Box(modifier) { content(null) }
        return
    }
    val loaded by viewModel.state.collectAsStateWithLifecycle()
    val ids = (loaded as? ResourceState.Content)?.value?.let { selectableIds(tasksOf(it)) }.orEmpty()
    TaskSelectionHost(selecting, ids, viewModel::refreshNow, modifier, content)
}

/** The header frame a [ResourceViewModel] screen draws while rows are selected; null without a selection. */
fun RowSelection?.headerFrame(): (@Composable (@Composable () -> Unit) -> Unit)? = this?.let { selection ->
    { header -> SelectionHeader(selection.state, selection.onEvent, selection.openSheet, header) }
}
