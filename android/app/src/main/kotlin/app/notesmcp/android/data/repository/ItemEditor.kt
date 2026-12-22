package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.errorOrNull
import app.notesmcp.android.core.result.meansStaleCopy
import app.notesmcp.android.data.outbox.isLocalRef
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.data.remote.PeopleApi
import app.notesmcp.android.data.remote.dto.ClearableField
import app.notesmcp.android.data.remote.dto.ItemPatchDto
import app.notesmcp.android.domain.comment.CommentTarget
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.edit.MAX_ATTACHMENT_BYTES
import app.notesmcp.android.domain.edit.queueable
import app.notesmcp.android.domain.task.TaskBoard
import java.util.Base64

/**
 * Changes to items that exist on the server (spec section 8). They need a write key and a connection, except complete,
 * reopen, snooze and due date, which wait in the outbox while offline (spec A10).
 */
interface ItemEditor {
    /** [refreshAfter] false lets a batch refresh the lists once at the end instead of once per item. */
    suspend fun perform(itemId: String, action: ItemAction, refreshAfter: Boolean = true): AppResult<Unit>

    /** True when a change goes to the server now (online, with a key that can write) rather than wait or be refused. */
    fun canSendNow(): Boolean

    /**
     * Stores the change to be sent in the background and returns at once, for callers with seconds to live (a
     * notification's button): the send survives the caller's process ending. Actions that cannot wait are performed.
     */
    suspend fun performLater(itemId: String, action: ItemAction): AppResult<Unit> = perform(itemId, action)
}

class DefaultItemEditor(
    private val api: NotesApi,
    private val people: PeopleApi,
    private val canWrite: () -> Boolean,
    private val isOnline: () -> Boolean,
    private val afterWrite: suspend (itemId: String, action: ItemAction) -> Unit,
    /** Keeps an action to send later (offline, or [performLater]); only [queueable] actions get here. */
    private val queue: suspend (itemId: String, action: ItemAction) -> AppResult<Unit>
) : ItemEditor {
    override fun canSendNow(): Boolean = isOnline() && canWrite()

    override suspend fun performLater(itemId: String, action: ItemAction): AppResult<Unit> {
        if (!action.queueable()) return perform(itemId, action)
        val refusal = refusal(itemId, action) ?: invalid(itemId, action)
        return if (refusal != null) AppResult.Failure(refusal) else queue(itemId, action)
    }

    override suspend fun perform(itemId: String, action: ItemAction, refreshAfter: Boolean): AppResult<Unit> {
        val refusal = refusal(itemId, action) ?: invalid(itemId, action)
        if (refusal != null) return AppResult.Failure(refusal)
        if (!isOnline()) return queue(itemId, action)
        val result = send(itemId, action)
        // A failed call changed nothing on the server; a stale refusal (changed or deleted there) means the saved copy
        // is out of date, so it is re-read and the page shows the latest version, or that the item is gone.
        val error = result.errorOrNull()
        if (refreshAfter && (error == null || error.meansStaleCopy)) afterWrite(itemId, action)
        return result
    }

    private fun refusal(itemId: String, action: ItemAction): AppError? = when {
        isLocalRef(itemId) -> AppError.NotAllowed(AppError.NotAllowed.Reason.PENDING_ITEM)
        !canWrite() -> AppError.NotAllowed(AppError.NotAllowed.Reason.READ_ONLY_KEY)
        !isOnline() && !action.queueable() -> AppError.NotAllowed(AppError.NotAllowed.Reason.OFFLINE)
        else -> null
    }

    private fun invalid(itemId: String, action: ItemAction): AppError? = when {
        action is ItemAction.Rename && action.title.isBlank() -> AppError.Validation("title", "must not be empty")
        action is ItemAction.EditTitleAndBody && action.title.isBlank() ->
            AppError.Validation("title", "must not be empty")
        action is ItemAction.Comment && action.body.isBlank() -> AppError.Validation("body", "must not be empty")
        action is ItemAction.EditComment && action.body.isBlank() -> AppError.Validation("body", "must not be empty")
        action is ItemAction.AddAttachment && action.bytes.size > MAX_ATTACHMENT_BYTES ->
            AppError.Validation("file", "larger than 5 MB")
        action is ItemAction.AddAttachment && action.fileName.isBlank() -> AppError.Validation("file", "needs a name")
        action is ItemAction.AddTag && action.name.trim().removePrefix("#").isBlank() ->
            AppError.Validation("tag", "must not be empty")
        action is ItemAction.AddLink && action.toId == itemId -> AppError.Validation("link", "cannot link to itself")
        action is ItemAction.AddWaitsOn && action.blockerId == itemId ->
            AppError.Validation("dependency", "cannot wait on itself")
        else -> null
    }

    private suspend fun send(itemId: String, action: ItemAction): AppResult<Unit> = when (action) {
        is ItemAction.Complete -> api.markDone(itemId, action.force)
        ItemAction.Reopen -> api.reopen(itemId)
        is ItemAction.Snooze -> api.snooze(itemId, action.until)
        ItemAction.Unsnooze -> api.unsnooze(itemId)
        ItemAction.Archive -> api.archive(itemId)
        ItemAction.Restore -> api.restore(itemId)
        ItemAction.Pin -> api.pin(itemId)
        ItemAction.Unpin -> api.unpin(itemId)
        is ItemAction.SetPriority -> api.setPriority(itemId, action.level?.name?.lowercase())
        is ItemAction.SetRepeat -> api.setRepeat(itemId, action.rule)
        is ItemAction.SetPlan -> api.setPlan(itemId, action.day, action.evening)
        is ItemAction.Rename ->
            api.editItem(
                itemId,
                ItemPatchDto(title = action.title.trim(), expectedUpdatedAt = action.expectedUpdatedAt)
            )
        is ItemAction.EditBody ->
            api.editItem(itemId, ItemPatchDto(body = action.body, expectedUpdatedAt = action.expectedUpdatedAt))
        is ItemAction.EditTitleAndBody -> api.editItem(
            itemId,
            ItemPatchDto(
                title = action.title.trim(),
                body = action.body,
                expectedUpdatedAt = action.expectedUpdatedAt
            )
        )
        is ItemAction.SetDue -> api.editItem(itemId, ItemPatchDto(due = action.due))
        ItemAction.ClearDue -> api.editItem(itemId, ItemPatchDto(clear = setOf(ClearableField.DUE)))
        is ItemAction.Comment -> api.addComment(itemId, action.body, action.idempotencyKey)
        is ItemAction.TickBodyTask -> api.tickBodyTask(itemId, action.line, action.checked, action.expectedUpdatedAt)
        else -> sendRelation(itemId, action)
    }

    /** Links, dependencies, project and tags: the edits that change how an item relates to others. */
    private suspend fun sendRelation(itemId: String, action: ItemAction): AppResult<Unit> = when (action) {
        is ItemAction.AddLink -> api.relations.addLink(itemId, action.toId)
        is ItemAction.AddAttachment -> api.uploadAttachment(
            itemId,
            action.fileName,
            Base64.getEncoder().encodeToString(action.bytes),
            action.idempotencyKey
        )
        is ItemAction.DeleteAttachment -> api.deleteAttachment(action.id)
        is ItemAction.RemoveLink -> api.relations.removeLink(itemId, action.toId, action.type)
        is ItemAction.AddWaitsOn -> api.relations.addDependency(action.blockerId, itemId)
        is ItemAction.RemoveWaitsOn -> api.relations.removeDependency(action.blockerId, itemId)
        is ItemAction.MoveToProject -> api.editItem(itemId, projectPatch(action.projectId))
        is ItemAction.SetAssignee -> people.setAssignee(itemId, action.name?.trim()?.ifBlank { null })
        is ItemAction.AddTag ->
            api.editItem(itemId, ItemPatchDto(addTags = listOf(action.name.trim().removePrefix("#"))))
        is ItemAction.RemoveTag -> api.editItem(itemId, ItemPatchDto(removeTags = listOf(action.name)))
        is ItemAction.BoardMove -> api.editItem(itemId, boardPatch(action))
        else -> sendComment(itemId, action)
    }

    /** Edits to a comment the server keeps on a local item. */
    private suspend fun sendComment(itemId: String, action: ItemAction): AppResult<Unit> = when (action) {
        is ItemAction.EditComment -> api.comments.edit(CommentTarget.item(itemId), action.commentId, action.body.trim())
        is ItemAction.DeleteComment -> api.comments.delete(CommentTarget.item(itemId), action.commentId)
        is ItemAction.RestoreComment -> api.comments.restore(CommentTarget.item(itemId), action.commentId)
        else -> AppResult.Failure(AppError.Validation(null, "unsupported action"))
    }

    private fun boardPatch(move: ItemAction.BoardMove): ItemPatchDto {
        val added = listOf(TaskBoard.DOING_TAG).takeIf { move.doing == true }
        val removed = listOf(TaskBoard.DOING_TAG).takeIf { move.doing == false }
        return if (move.label) {
            ItemPatchDto(done = move.done, addLabels = added, removeLabels = removed)
        } else {
            ItemPatchDto(done = move.done, addTags = added, removeTags = removed)
        }
    }

    private fun projectPatch(projectId: String?) = if (projectId == null) {
        ItemPatchDto(clear = setOf(ClearableField.PROJECT))
    } else {
        ItemPatchDto(projectId = projectId)
    }
}
