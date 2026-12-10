package app.notesmcp.android.ui.feature.tasks

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.task.DueBucket
import app.notesmcp.android.domain.task.SavedView
import app.notesmcp.android.domain.task.SectionKey
import app.notesmcp.android.domain.task.TaskGroup
import app.notesmcp.android.domain.task.TaskOrder
import app.notesmcp.android.domain.task.TaskQuery
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.Chip
import app.notesmcp.android.ui.designsystem.components.SwitchRow
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.feature.projects.CatalogEvent
import app.notesmcp.android.ui.feature.projects.CatalogUiState

/** What the "Filter and display" sheet reads and changes: the current choices and the saved views. */
class TaskViewSheetState(
    val query: TaskQuery,
    val views: List<SavedView>,
    val catalog: CatalogUiState,
    val mineAvailable: Boolean = true
)

/** Group by, Order, and the views saved on the server (spec 9.3). Drawn by the screen, outside the list. */
@Composable
fun TaskViewSheet(
    visible: Boolean,
    state: TaskViewSheetState,
    onEvent: (TasksUiEvent) -> Unit,
    onCatalog: (CatalogEvent) -> Unit,
    onSaveCurrent: () -> Unit,
    onClose: () -> Unit
) {
    BottomSheet(visible = visible, onDismiss = onClose) {
        AppText(stringResource(R.string.tasks_view_title), style = AppTheme.type.dialogTitle)
        SwitchRow(stringResource(R.string.tasks_show_done), state.query.showDone, {
            onEvent(TasksUiEvent.ShowDoneChanged(it))
        })
        SwitchRow(stringResource(R.string.tasks_assigned_to_me), state.query.mine, {
            onEvent(TasksUiEvent.MineChanged(it))
        }, enabled = state.mineAvailable || state.query.mine)
        // Nothing can match until a name is set (or a source marks tasks as mine): say where, as the web does.
        if (!state.mineAvailable) MutedText(stringResource(R.string.tasks_mine_needs_name))
        if (state.query.group == TaskGroup.STATUS) LayoutChips(state.query.board, onEvent)
        ChipRow(stringResource(R.string.tasks_group_by)) {
            TaskGroup.entries.forEach { group ->
                Chip(
                    stringResource(group.label()),
                    selected = state.query.group == group,
                    onClick = { onEvent(TasksUiEvent.GroupChanged(group)) }
                )
            }
        }
        ChipRow(stringResource(R.string.tasks_order_by)) {
            TaskOrder.entries.forEach { order ->
                Chip(
                    stringResource(order.label()),
                    selected = state.query.order == order,
                    onClick = { onEvent(TasksUiEvent.OrderChanged(order)) }
                )
            }
        }
        SavedViewList(state, onEvent, onCatalog, onSaveCurrent, onClose)
    }
}

@Composable
private fun SavedViewList(
    state: TaskViewSheetState,
    onEvent: (TasksUiEvent) -> Unit,
    onCatalog: (CatalogEvent) -> Unit,
    onSaveCurrent: () -> Unit,
    onClose: () -> Unit
) {
    val available = state.catalog.available
    val explain = { onCatalog(CatalogEvent.TappedUnavailable) }
    AppText(stringResource(R.string.tasks_saved_views), style = AppTheme.type.bodyStrong)
    if (state.views.isEmpty()) {
        AppText(
            stringResource(R.string.tasks_no_saved_views),
            style = AppTheme.type.secondary,
            color = AppTheme.colors.ink3
        )
    }
    state.views.forEach { view ->
        Row(
            Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
            verticalAlignment = Alignment.CenterVertically
        ) {
            AppButton(
                view.name,
                {
                    onEvent(TasksUiEvent.ViewApplied(view.query))
                    onClose()
                },
                Modifier.weight(1f),
                style = ButtonStyle.QUIET
            )
            Guarded(available, explain) {
                AppButton(
                    stringResource(R.string.action_delete),
                    { onCatalog(CatalogEvent.Run(CatalogAction.DeleteView(view.id, view.name, view.query))) },
                    style = ButtonStyle.DANGER,
                    enabled = available
                )
            }
        }
    }
    Guarded(available, explain) {
        AppButton(
            stringResource(R.string.tasks_save_view),
            onSaveCurrent,
            Modifier.fillMaxWidth(),
            enabled = available,
            fillWidth = true
        )
    }
}

@Composable
private fun ChipRow(title: String, content: @Composable () -> Unit) {
    AppText(title, style = AppTheme.type.bodyStrong)
    Row(
        Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(bottom = Spacing.xs),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm)
    ) { content() }
}

/** The heading over a section of the grouped list. */
@Composable
fun SectionKey.title(): String = when (this) {
    SectionKey.Everything -> ""
    is SectionKey.Project -> name ?: stringResource(R.string.tasks_no_project)
    is SectionKey.Status -> stringResource(
        when {
            done -> R.string.status_done
            status == TaskStatus.OVERDUE -> R.string.status_overdue
            status == TaskStatus.WAITING -> R.string.status_waiting
            else -> R.string.status_open
        }
    )
    is SectionKey.Due -> stringResource(bucket.label())
}

private fun DueBucket.label(): Int = when (this) {
    DueBucket.OVERDUE -> R.string.status_overdue
    DueBucket.TODAY -> R.string.tasks_due_today
    DueBucket.THIS_WEEK -> R.string.tasks_due_this_week
    DueBucket.LATER -> R.string.tasks_due_later
    DueBucket.NO_DATE -> R.string.tasks_due_none
}

@Composable
private fun LayoutChips(board: Boolean, onEvent: (TasksUiEvent) -> Unit) {
    ChipRow(stringResource(R.string.tasks_show_as)) {
        listOf(false to R.string.board_list, true to R.string.board_board).forEach { (value, label) ->
            Chip(stringResource(label), selected = board == value, onClick = {
                onEvent(TasksUiEvent.BoardChanged(value))
            })
        }
    }
}

private fun TaskGroup.label(): Int = when (this) {
    TaskGroup.NONE -> R.string.tasks_group_none
    TaskGroup.PROJECT -> R.string.tasks_group_project
    TaskGroup.STATUS -> R.string.tasks_group_status
    TaskGroup.DUE -> R.string.tasks_group_due
}

private fun TaskOrder.label(): Int = when (this) {
    TaskOrder.DEFAULT -> R.string.tasks_order_default
    TaskOrder.DUE -> R.string.tasks_order_due
    TaskOrder.PRIORITY -> R.string.tasks_order_priority
    TaskOrder.TITLE -> R.string.tasks_order_title
}
