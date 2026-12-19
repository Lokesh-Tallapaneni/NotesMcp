package app.notesmcp.android.domain.edit

import app.notesmcp.android.domain.model.Priority
import java.util.UUID

/** One change to an item that already exists on the server. All of these need a connection and a write key. */
sealed interface ItemAction {
    /** [force] completes it even while it still waits on unfinished items. */
    data class Complete(val force: Boolean = false) : ItemAction

    data object Reopen : ItemAction

    /** [until] is an ISO date-time with offset. */
    data class Snooze(val until: String) : ItemAction

    data object Unsnooze : ItemAction

    data object Archive : ItemAction

    data object Restore : ItemAction

    data object Pin : ItemAction

    data object Unpin : ItemAction

    /** A null level clears the priority. */
    data class SetPriority(val level: Priority?) : ItemAction

    /** Repeats a local task: [rule] is a phrase the server reads (daily, weekly, every weekday, none to stop). */
    data class SetRepeat(val rule: String?) : ItemAction

    /** Plans the task for [day] (today, tomorrow, a date, or none), apart from its deadline. */
    data class SetPlan(val day: String?, val evening: Boolean = false) : ItemAction

    /** [expectedUpdatedAt] makes the server refuse the edit if the item changed since it was read. */
    data class Rename(val title: String, val expectedUpdatedAt: String?) : ItemAction

    data class EditBody(val body: String, val expectedUpdatedAt: String?) : ItemAction

    /** A title and a body changed together; they go in one request so neither edit is lost. */
    data class EditTitleAndBody(val title: String, val body: String, val expectedUpdatedAt: String?) : ItemAction

    /** [undo] puts the previous due date back, when the caller knew it. */
    data class SetDue(val due: String, val undo: ItemAction? = null) : ItemAction

    /**
     * Ticks or unticks the checkbox on the body's 0-based [line] of the note as read at [expectedUpdatedAt]; a line
     * number names a checkbox only in that version, so the server refuses the tick once the note has changed.
     */
    data class TickBodyTask(val line: Int, val checked: Boolean, val expectedUpdatedAt: String) : ItemAction

    data object ClearDue : ItemAction

    /** The key lets the server recognise a repeat of the same comment. */
    data class Comment(val body: String, val idempotencyKey: String = UUID.randomUUID().toString()) : ItemAction

    /** Changes a comment the server keeps; [previous] is its text before, so Undo can put it back. */
    data class EditComment(val commentId: String, val body: String, val previous: String) : ItemAction

    /** Deletes a kept comment; the server keeps it so [RestoreComment] (Undo) brings it back. */
    data class DeleteComment(val commentId: String) : ItemAction

    data class RestoreComment(val commentId: String) : ItemAction

    /** This item points at [toId] (a "references" link). */
    data class AddLink(val toId: String) : ItemAction

    /** Moves the item into [projectId]; null takes it out of any project. */
    data class MoveToProject(val projectId: String?) : ItemAction

    /** Assigns a local task to a person by name (free text), or clears it with null. */
    data class SetAssignee(val name: String?) : ItemAction

    data class AddTag(val name: String) : ItemAction

    /** Attaches a file (at most [MAX_ATTACHMENT_BYTES]). */
    class AddAttachment(
        val fileName: String,
        val bytes: ByteArray,
        val idempotencyKey: String = UUID.randomUUID().toString()
    ) : ItemAction

    data class DeleteAttachment(val id: String) : ItemAction

    data class RemoveTag(val name: String) : ItemAction

    /** [type] is the link's own type: the server removes only a link of exactly that type. */
    data class RemoveLink(val toId: String, val type: String = DEFAULT_LINK_TYPE) : ItemAction

    /** This item can only be finished after [blockerId]. */
    data class AddWaitsOn(val blockerId: String) : ItemAction

    data class RemoveWaitsOn(val blockerId: String) : ItemAction

    /**
     * A task moved on the board: [done] completes or reopens it, [doing] adds or removes the "doing" tag, as a label
     * in the other tool when [label] (a synced task), so teammates see it there; a null part stays as it is.
     */
    data class BoardMove(val done: Boolean?, val doing: Boolean?, val label: Boolean) : ItemAction
}

/** The source of items made in NotesMCP itself; items from any other source are synced from a provider. */
const val LOCAL_SOURCE = "local"

/**
 * Whether the server allows this only on a local item: a synced provider item refuses it with `read_only`.
 * Completing, due date, priority, comments, pins, links and dependencies go to the provider or stay local.
 */
fun ItemAction.needsLocalItem(): Boolean = when (this) {
    ItemAction.Archive, ItemAction.Restore, is ItemAction.Snooze, ItemAction.Unsnooze -> true
    is ItemAction.Rename, is ItemAction.EditBody, is ItemAction.EditTitleAndBody, is ItemAction.TickBodyTask -> true
    is ItemAction.MoveToProject, is ItemAction.AddTag, is ItemAction.RemoveTag -> true
    else -> false
}

/** The actions that can wait in the outbox while offline; each one is safe to send again (spec A10). */
fun ItemAction.queueable(): Boolean = when (this) {
    is ItemAction.Complete -> !force
    ItemAction.Reopen, is ItemAction.Snooze, ItemAction.Unsnooze, is ItemAction.SetDue, ItemAction.ClearDue -> true
    else -> false
}

/** Whether the item's comment thread can look different after this action. */
fun ItemAction.touchesComments(): Boolean = when (this) {
    is ItemAction.Comment, is ItemAction.EditComment, is ItemAction.DeleteComment, is ItemAction.RestoreComment -> true
    else -> false
}

/** Whether the Notes list can look different after this action. */
fun ItemAction.touchesNotes(): Boolean = when (this) {
    ItemAction.Pin, ItemAction.Unpin, ItemAction.Archive, ItemAction.Restore -> true
    is ItemAction.Rename, is ItemAction.EditBody, is ItemAction.EditTitleAndBody, is ItemAction.TickBodyTask -> true
    is ItemAction.MoveToProject, is ItemAction.AddTag, is ItemAction.RemoveTag -> true
    else -> false
}

/** The server accepts attachments up to 5 MiB. */
const val MAX_ATTACHMENT_BYTES = 5 * 1024 * 1024

/** The type of a link made by hand in the app and of a plain [[wiki link]]. */
const val DEFAULT_LINK_TYPE = "references"
