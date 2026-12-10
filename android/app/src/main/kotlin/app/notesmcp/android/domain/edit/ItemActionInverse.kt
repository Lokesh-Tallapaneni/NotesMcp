package app.notesmcp.android.domain.edit

/**
 * The action that takes this one back, for Undo; null when there is nothing to restore to (the previous snooze or
 * priority is not known here). Only the pairs that are exact opposites are listed.
 */
fun ItemAction.inverse(): ItemAction? = when (this) {
    is ItemAction.Complete -> ItemAction.Reopen
    ItemAction.Reopen -> ItemAction.Complete()
    is ItemAction.Snooze -> ItemAction.Unsnooze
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
