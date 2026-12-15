package app.notesmcp.android.ui.feature.item

import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.edit.inverseOnItem
import app.notesmcp.android.ui.common.CompleteHaptic
import app.notesmcp.android.ui.common.buzzes
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.common.namedDoneText
import app.notesmcp.android.ui.designsystem.components.ToastHost
import app.notesmcp.android.ui.designsystem.components.ToastMessage

/** The one-line message after an action: what happened to [title] (with Undo when it can be undone), or why not. */
@Composable
fun ActionToast(
    notice: ActionNotice?,
    title: String,
    onEvent: (ItemActionsEvent) -> Unit,
    modifier: Modifier = Modifier
) {
    CompleteHaptic(
        id = notice?.id,
        completed = (notice as? ActionNotice.Done)?.action?.buzzes() == true ||
            (notice as? ActionNotice.Queued)?.action?.buzzes() == true
    )
    val text = when (notice) {
        null -> null
        is ActionNotice.Done -> title.takeIf { it.isNotBlank() }?.let { namedDoneText(notice.action, it) }
            ?: stringResource(notice.action.doneLabel())
        is ActionNotice.Queued -> stringResource(R.string.notice_queued)
        is ActionNotice.Failed -> notice.error.message()
        is ActionNotice.Message -> stringResource(notice.messageRes)
        is ActionNotice.ReadOnly -> stringResource(R.string.item_read_only_source, notice.source)
        is ActionNotice.Unavailable ->
            stringResource(if (notice.offline) R.string.error_needs_connection else R.string.error_view_only_key)
    }
    ToastHost(
        message = notice?.let { shown ->
            val back = (shown as? ActionNotice.Done)?.action?.inverseOnItem()
            ToastMessage(shown.id, text.orEmpty(), undo = back?.let { { onEvent(ItemActionsEvent.Run(it)) } })
        },
        onDismiss = { id -> onEvent(ItemActionsEvent.DismissNotice(id)) },
        modifier = modifier
    )
}

private fun ItemAction.doneLabel(): Int = when (this) {
    is ItemAction.Complete, ItemAction.Reopen, is ItemAction.Snooze, ItemAction.Unsnooze, ItemAction.Archive,
    ItemAction.Restore, ItemAction.Pin, ItemAction.Unpin -> R.string.notice_done_saved
    is ItemAction.Comment, is ItemAction.EditComment, is ItemAction.RestoreComment -> R.string.notice_done_comment
    is ItemAction.DeleteComment -> R.string.notice_done_removed
    is ItemAction.AddLink, is ItemAction.AddWaitsOn, is ItemAction.AddTag, is ItemAction.AddAttachment ->
        R.string.notice_done_added
    is ItemAction.DeleteAttachment -> R.string.notice_done_removed
    is ItemAction.MoveToProject -> R.string.notice_done_saved
    is ItemAction.SetAssignee -> if (name == null) R.string.notice_done_unassigned else R.string.notice_done_assigned
    is ItemAction.RemoveTag -> R.string.notice_done_removed
    is ItemAction.RemoveLink, is ItemAction.RemoveWaitsOn -> R.string.notice_done_removed
    is ItemAction.SetPriority, is ItemAction.SetRepeat, is ItemAction.SetPlan,
    is ItemAction.Rename, is ItemAction.EditBody, is ItemAction.EditTitleAndBody,
    is ItemAction.TickBodyTask,
    is ItemAction.SetDue, ItemAction.ClearDue, is ItemAction.BoardMove -> R.string.notice_done_saved
}
