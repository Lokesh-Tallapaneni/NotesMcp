package app.notesmcp.android.domain.edit

/**
 * The action that takes this one back, for Undo; null when there is nothing to restore to (the previous snooze is
 * not known here). Only the pairs that are exact opposites are listed; a due date, priority or plan set where the
 * previous value was known carries its own undo.
 */
fun ItemAction.inverse(): ItemAction? = when (this) {
    is ItemAction.Complete -> ItemAction.Reopen
    ItemAction.Reopen -> ItemAction.Complete()
    is ItemAction.Snooze -> ItemAction.Unsnooze
    is ItemAction.SetDue -> undo
    is ItemAction.SetPriority -> undo
    is ItemAction.SetPlan -> undo
    ItemAction.Archive -> ItemAction.Restore
    ItemAction.Restore -> ItemAction.Archive
    ItemAction.Pin -> ItemAction.Unpin
    ItemAction.Unpin -> ItemAction.Pin
    is ItemAction.BoardMove -> ItemAction.BoardMove(done?.not(), doing?.not(), label)
    is ItemAction.EditComment -> ItemAction.EditComment(commentId, previous, body)
    is ItemAction.DeleteComment -> ItemAction.RestoreComment(commentId)
    is ItemAction.RestoreComment -> ItemAction.DeleteComment(commentId)
    else -> null
}

/**
 * [inverse], plus what is exact only on one item's page: a tag removed there was one the item had (its chip was
 * shown), so adding it back undoes it. Not in a batch, where some items may never have had the tag, nor for an added
 * tag, which the item may already have had.
 */
fun ItemAction.inverseOnItem(): ItemAction? =
    inverse() ?: (this as? ItemAction.RemoveTag)?.let { ItemAction.AddTag(it.name) }
