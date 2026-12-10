package app.notesmcp.android.ui.feature.records

import androidx.annotation.StringRes
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.data.repository.RecordCommentChange
import app.notesmcp.android.domain.model.ItemComment
import app.notesmcp.android.ui.common.CommentDialog
import app.notesmcp.android.ui.common.CommentThreadActions
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.designsystem.components.ToastHost
import app.notesmcp.android.ui.designsystem.components.ToastMessage

/** What the thread's buttons do on a record's page; [edit] opens the box for a new comment (null) or one to change. */
internal fun recordCommentActions(
    thread: RecordCommentsState,
    comments: RecordCommentsViewModel,
    edit: (ItemComment?) -> Unit
): CommentThreadActions = CommentThreadActions(
    canWrite = thread.canWrite && !thread.busy,
    onAdd = { edit(null) },
    onEdit = edit,
    onDelete = { comment -> comment.id?.let { comments.change(RecordCommentChange.Delete(it)) } },
    onExplain = comments::explain
)

/** The box for a new comment ([editing] null) or for changing one; @ offers the people of the record's project. */
@Composable
internal fun RecordCommentBox(
    projectId: String,
    editing: ItemComment?,
    comments: RecordCommentsViewModel,
    close: () -> Unit
) {
    val id = editing?.id
    CommentDialog(
        projectId,
        onSave = { text ->
            close()
            val change = if (editing == null || id == null) {
                RecordCommentChange.Add(text)
            } else {
                RecordCommentChange.Edit(id, text, editing.body)
            }
            comments.change(change)
        },
        onDismiss = close,
        initial = editing?.body.orEmpty(),
        title = stringResource(if (id == null) R.string.item_add_comment else R.string.item_edit_comment)
    )
}

/** "Comment added to: Acme", the web's words; a delete or an edit offers Undo. */
@Composable
internal fun RecordCommentToast(
    notice: RecordCommentNotice?,
    title: String,
    comments: RecordCommentsViewModel,
    modifier: Modifier = Modifier
) {
    val text = when (notice) {
        null -> ""
        is RecordCommentNotice.Done -> stringResource(notice.change.doneRes(), title)
        is RecordCommentNotice.Failed -> notice.error.message()
    }
    ToastHost(
        message = notice?.let { shown ->
            val undo = (shown as? RecordCommentNotice.Done)?.takeIf { it.undo != null }
            ToastMessage(shown.id, text, undo = undo?.let { { comments.undo(it.id) } })
        },
        onDismiss = comments::dismissNotice,
        modifier = modifier
    )
}

@StringRes
private fun RecordCommentChange.doneRes(): Int = when (this) {
    is RecordCommentChange.Add -> R.string.toast_comment_added
    is RecordCommentChange.Edit -> R.string.toast_comment_edited
    is RecordCommentChange.Delete -> R.string.toast_comment_deleted
    is RecordCommentChange.Restore -> R.string.toast_comment_restored
}
