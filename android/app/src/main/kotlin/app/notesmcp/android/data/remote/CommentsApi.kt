package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.remote.dto.CommentBodyDto
import app.notesmcp.android.data.remote.dto.CommentsDto
import app.notesmcp.android.data.remote.dto.RecordCommentRequestDto
import app.notesmcp.android.domain.comment.CommentTarget
import kotlinx.serialization.json.JsonElement

/**
 * The comment threads the server keeps (a local item's and a record's): read a record's, add to it, and edit, delete
 * or restore a kept comment on either. A synced item's comments are read and posted through [NotesApi].
 */
class CommentsApi(private val client: ApiClient) {
    suspend fun recordComments(recordId: String): AppResult<CommentsDto> =
        client.get(Endpoints.recordComments(recordId), mapOf("limit" to LIMIT), CommentsDto.serializer())

    suspend fun addToRecord(recordId: String, body: String): AppResult<Unit> =
        client.post(
            Endpoints.COMMENTS,
            ApiClient.defaultJson.encodeToString(
                RecordCommentRequestDto.serializer(),
                RecordCommentRequestDto(recordId, body)
            ),
            strategy = JsonElement.serializer()
        ).map { }

    suspend fun edit(target: CommentTarget, commentId: String, body: String): AppResult<Unit> =
        client.patch(one(target, commentId), encode(body), JsonElement.serializer()).map { }

    suspend fun delete(target: CommentTarget, commentId: String): AppResult<Unit> =
        client.delete(one(target, commentId), strategy = JsonElement.serializer()).map { }

    suspend fun restore(target: CommentTarget, commentId: String): AppResult<Unit> {
        val path = when (target.kind) {
            CommentTarget.Kind.ITEM -> Endpoints.itemCommentRestore(target.id, commentId)
            CommentTarget.Kind.RECORD -> Endpoints.recordCommentRestore(target.id, commentId)
        }
        return client.post(path, "{}", strategy = JsonElement.serializer()).map { }
    }

    private fun one(target: CommentTarget, commentId: String): String = when (target.kind) {
        CommentTarget.Kind.ITEM -> Endpoints.itemComment(target.id, commentId)
        CommentTarget.Kind.RECORD -> Endpoints.recordComment(target.id, commentId)
    }

    private fun encode(body: String): String =
        ApiClient.defaultJson.encodeToString(CommentBodyDto.serializer(), CommentBodyDto(body))

    private companion object {
        const val LIMIT = "100"
    }
}
