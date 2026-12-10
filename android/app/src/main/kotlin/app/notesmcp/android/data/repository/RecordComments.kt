package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.mapper.toComments
import app.notesmcp.android.data.remote.CommentsApi
import app.notesmcp.android.domain.comment.CommentTarget
import app.notesmcp.android.domain.model.ItemComment

/** A change to a record's thread; each one says how to undo it. */
sealed interface RecordCommentChange {
    data class Add(val body: String) : RecordCommentChange

    data class Edit(val commentId: String, val body: String, val previous: String) : RecordCommentChange

    data class Delete(val commentId: String) : RecordCommentChange

    data class Restore(val commentId: String) : RecordCommentChange

    /** The change Undo makes; an added comment is not undone here (its id is only known after the save). */
    fun inverse(): RecordCommentChange? = when (this) {
        is Add -> null
        is Edit -> Edit(commentId, previous, body)
        is Delete -> Restore(commentId)
        is Restore -> Delete(commentId)
    }
}

/** A record's comments: read, added, edited, deleted and restored online with a write key. */
interface RecordComments {
    suspend fun list(recordId: String): AppResult<List<ItemComment>>

    /** Why nothing can be written now (offline, or a read-only key), or null when it can. */
    fun unavailable(): AppError?

    suspend fun apply(recordId: String, change: RecordCommentChange): AppResult<Unit>
}

class DefaultRecordComments(
    private val api: CommentsApi,
    private val canWrite: () -> Boolean,
    private val isOnline: () -> Boolean
) : RecordComments {
    override suspend fun list(recordId: String): AppResult<List<ItemComment>> =
        api.recordComments(recordId).map { it.toComments() }

    override fun unavailable(): AppError? = when {
        !canWrite() -> AppError.NotAllowed(AppError.NotAllowed.Reason.READ_ONLY_KEY)
        !isOnline() -> AppError.NotAllowed(AppError.NotAllowed.Reason.OFFLINE)
        else -> null
    }

    override suspend fun apply(recordId: String, change: RecordCommentChange): AppResult<Unit> {
        refusal(change)?.let { return AppResult.Failure(it) }
        val target = CommentTarget.record(recordId)
        return when (change) {
            is RecordCommentChange.Add -> api.addToRecord(recordId, change.body.trim())
            is RecordCommentChange.Edit -> api.edit(target, change.commentId, change.body.trim())
            is RecordCommentChange.Delete -> api.delete(target, change.commentId)
            is RecordCommentChange.Restore -> api.restore(target, change.commentId)
        }
    }

    private fun refusal(change: RecordCommentChange): AppError? {
        val text = (change as? RecordCommentChange.Add)?.body ?: (change as? RecordCommentChange.Edit)?.body
        return unavailable() ?: AppError.Validation("body", "must not be empty").takeIf { text?.isBlank() == true }
    }
}
