package app.notesmcp.android.ui.common

import androidx.annotation.StringRes
import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.format.dueDay

/** "Completed: Call Sam": what [action] did to the item called [title], or null when it has no named form. */
@Composable
fun namedDoneText(action: ItemAction, title: String): String? {
    if (action is ItemAction.Snooze) {
        dueDay(action.until, LocalServerZone.current)?.let {
            return stringResource(R.string.toast_snoozed_until, dayText(it), title)
        }
    }
    if (action is ItemAction.SetAssignee && action.name != null) {
        return stringResource(R.string.toast_assigned, action.name, title)
    }
    return action.namedDoneRes()?.let { stringResource(it, title) }
}

/** The "<Done>: %1$s" wording for [this], the same words as the web's toasts; null for edits that have none. */
@StringRes
fun ItemAction.namedDoneRes(): Int? = when (this) {
    is ItemAction.Complete -> R.string.toast_completed
    ItemAction.Reopen -> R.string.toast_reopened
    is ItemAction.Snooze -> R.string.toast_snoozed
    ItemAction.Unsnooze -> R.string.toast_unsnoozed
    ItemAction.Archive -> R.string.toast_archived
    ItemAction.Restore -> R.string.toast_restored
    ItemAction.Pin -> R.string.toast_pinned
    ItemAction.Unpin -> R.string.toast_unpinned
    is ItemAction.SetAssignee -> if (name == null) R.string.toast_unassigned else R.string.toast_assigned
    is ItemAction.BoardMove -> boardMoveRes()
    is ItemAction.Comment -> R.string.toast_comment_added
    is ItemAction.EditComment -> R.string.toast_comment_edited
    is ItemAction.DeleteComment -> R.string.toast_comment_deleted
    is ItemAction.RestoreComment -> R.string.toast_comment_restored
    else -> null
}

/** The same words as the web board's toasts: what the move made of the task. */
@StringRes
private fun ItemAction.BoardMove.boardMoveRes(): Int = when {
    done == true -> R.string.toast_completed
    doing == true -> R.string.toast_doing
    done == false -> R.string.toast_reopened
    else -> R.string.toast_back_to_todo
}
