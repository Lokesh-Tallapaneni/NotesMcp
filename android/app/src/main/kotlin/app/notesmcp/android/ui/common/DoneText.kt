package app.notesmcp.android.ui.common

import androidx.annotation.StringRes
import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.format.Markdown
import app.notesmcp.android.domain.format.dueDay
import app.notesmcp.android.domain.model.Priority

/** "Completed: Call Sam": what [action] did to the item called [title], or null when it has no named form. */
@Composable
fun namedDoneText(action: ItemAction, title: String): String? {
    val snoozedDay = (action as? ItemAction.Snooze)?.let { dueDay(it.until, LocalServerZone.current) }
    return when {
        snoozedDay != null -> stringResource(R.string.toast_snoozed_until, dayText(snoozedDay), title)
        action is ItemAction.SetAssignee && action.name != null ->
            stringResource(R.string.toast_assigned, action.name, title)
        action is ItemAction.AddTag -> stringResource(R.string.toast_tagged, action.name, title)
        action is ItemAction.RemoveTag -> stringResource(R.string.toast_untagged, action.name, title)
        // A rename is named by its new title, as the web's "Saved: <title after>".
        action is ItemAction.Rename -> stringResource(R.string.toast_saved, Markdown.plainTitle(action.title))
        action is ItemAction.EditTitleAndBody ->
            stringResource(R.string.toast_saved, Markdown.plainTitle(action.title))
        else -> action.namedDoneRes()?.let { stringResource(it, title) }
    }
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
    is ItemAction.EditBody, is ItemAction.EditTitleAndBody, is ItemAction.Rename -> R.string.toast_saved
    is ItemAction.SetPriority -> priorityRes()
    is ItemAction.SetPlan -> planRes()
    else -> null
}

@StringRes
private fun ItemAction.SetPriority.priorityRes(): Int = when (level) {
    Priority.URGENT -> R.string.toast_priority_urgent
    Priority.HIGH -> R.string.toast_priority_high
    Priority.MEDIUM -> R.string.toast_priority_medium
    Priority.LOW -> R.string.toast_priority_low
    null -> R.string.toast_priority_cleared
}

/** The web's "Planned for today" words; a plan for another date keeps the short wording. */
@StringRes
private fun ItemAction.SetPlan.planRes(): Int? = when {
    day == null -> R.string.toast_plan_removed
    day == PLAN_TODAY && evening -> R.string.toast_planned_evening
    day == PLAN_TODAY -> R.string.toast_planned_today
    day == PLAN_TOMORROW && !evening -> R.string.toast_planned_tomorrow
    else -> null
}

private const val PLAN_TODAY = "today"
private const val PLAN_TOMORROW = "tomorrow"

/** The same words as the web board's toasts: what the move made of the task. */
@StringRes
private fun ItemAction.BoardMove.boardMoveRes(): Int = when {
    done == true -> R.string.toast_completed
    doing == true -> R.string.toast_doing
    done == false -> R.string.toast_reopened
    else -> R.string.toast_back_to_todo
}
