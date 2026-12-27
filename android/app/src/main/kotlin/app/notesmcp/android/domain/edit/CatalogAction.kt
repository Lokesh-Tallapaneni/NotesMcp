package app.notesmcp.android.domain.edit

import app.notesmcp.android.domain.model.AgentMainAction
import app.notesmcp.android.domain.task.TaskQuery

/** A change to a project, tag, saved view, agent rule, running agent or source. Rules, agents and sync need admin. */
sealed interface CatalogAction {
    /** A new project, top-level or under [parentId]. The key lets the server recognise a repeat of the request. */
    data class CreateProject(
        val name: String,
        val idempotencyKey: String = java.util.UUID.randomUUID().toString(),
        val parentId: String? = null
    ) : CatalogAction

    /** Puts a project under [parentId], or at the top level when null. */
    data class MoveProject(val projectId: String, val parentId: String?) : CatalogAction

    /** A new, unused tag. */
    data class CreateTag(val name: String) : CatalogAction

    data class RenameProject(val projectId: String, val name: String) : CatalogAction

    /** Sets a project's target to [target] (a date or words, read by the server), or clears it when null. */
    data class SetProjectTarget(val projectId: String, val name: String, val target: String?) : CatalogAction

    /** [name] is for the toast. */
    data class ArchiveProject(val projectId: String, val name: String = "") : CatalogAction

    /** Brings an archived project back; [name] is for the toast. */
    data class UnarchiveProject(val projectId: String, val name: String) : CatalogAction

    /** Stars or unstars a project: starred ones are the Menu's and the web sidebar's list. [name] is for the toast. */
    data class StarProject(val projectId: String, val name: String, val starred: Boolean) : CatalogAction

    data class RenameTag(val name: String, val newName: String) : CatalogAction

    /** Moves every use of [name] to the existing tag [into]. */
    data class MergeTag(val name: String, val into: String) : CatalogAction

    data class DeleteTag(val name: String) : CatalogAction

    /** Saves the Tasks choices in [query] under [name]; the web shows the same view. */
    data class SaveView(
        val name: String,
        val query: TaskQuery,
        val idempotencyKey: String = java.util.UUID.randomUUID().toString()
    ) : CatalogAction

    /** Gives a saved view a new [name]; its choices stay. */
    data class RenameView(val id: String, val name: String) : CatalogAction

    /** Removes a saved view; [name] and [query] let Undo save it again as it was. */
    data class DeleteView(val id: String, val name: String = "", val query: TaskQuery? = null) : CatalogAction

    /** Admin only: delete archived items for good. */
    data class DeleteForever(val ids: List<String>) : CatalogAction

    /** Admin only: delete every archived local item; [count] is how many the server counted when it was asked. */
    data class EmptyArchive(val count: Int) : CatalogAction

    /** Admin only: switch an agent review rule on or off. */
    data class SetRule(val rule: String, val enabled: Boolean, val label: String) : CatalogAction

    /** Admin only: sync one connected source now. */
    data class SyncSource(val name: String) : CatalogAction

    /** Admin only: forget a source's sign-in; [purge] also deletes its items here. [title] is for the toast. */
    data class DisconnectSource(val name: String, val title: String, val purge: Boolean) : CatalogAction

    /** Admin only: sync every connected source now. */
    data object SyncAll : CatalogAction

    /** Admin only: start, stop or restart an agent NotesMCP runs; [name] is for the toast. */
    data class RunAgent(val id: String, val name: String, val action: AgentMainAction) : CatalogAction

    /** Admin only: let a run of an automation start; [title] is for the toast. */
    data class StartRun(val runId: String, val title: String) : CatalogAction

    /** Admin only: don't run it. */
    data class SkipRun(val runId: String, val title: String) : CatalogAction

    /** Admin only: archive a chat with agents; [title] is for the toast, whose Undo restores it. */
    data class ArchiveChat(val chatId: String, val title: String) : CatalogAction

    /** Admin only: bring an archived chat back to the list. */
    data class RestoreChat(val chatId: String, val title: String) : CatalogAction

    /** Admin only: bring an archived group of agents back, with its conversations. */
    data class RestoreGroup(val groupId: String, val name: String) : CatalogAction

    /** Admin only: send agents' held messages; [to] and [preview] name a single one in the toast. */
    data class SendHeld(val messageIds: List<String>, val to: String, val preview: String) : CatalogAction

    /** Admin only: don't send a held message, telling its [author] the [reason] if there is one. */
    data class DeclineHeld(val messageId: String, val author: String, val to: String, val reason: String) :
        CatalogAction
}

/**
 * How a catalog action ended when it did not fail: done, (a source sync) still running on the server, or (a run)
 * waiting for its turn.
 */
enum class CatalogDone { DONE, STILL_RUNNING, MOVED_TO_ROOT, STILL_CONNECTED, QUEUED }

/** The action that takes this one back, offered as Undo on its toast; null when there is none. */
fun CatalogAction.undo(): CatalogAction? = when (this) {
    is CatalogAction.UnarchiveProject -> CatalogAction.ArchiveProject(projectId, name)
    is CatalogAction.StarProject -> copy(starred = !starred)
    is CatalogAction.ArchiveChat -> CatalogAction.RestoreChat(chatId, title)
    is CatalogAction.DeleteView -> query?.let { CatalogAction.SaveView(name, it) }
    else -> null
}

/** A typed tag name as the server stores it: no leading #, trimmed, lowercase, spaces as hyphens. */
fun storedTagName(typed: String): String = typed.trim().removePrefix("#").trim().lowercase().replace(" ", "-")

/** Renaming [tag] to [typed]: another tag's name merges [tag] into it, as the server does; else a rename. */
fun renameOrMerge(tag: String, typed: String, existing: Collection<String>): CatalogAction {
    val stored = storedTagName(typed)
    val other = stored != tag && stored in existing
    return if (other) CatalogAction.MergeTag(tag, stored) else CatalogAction.RenameTag(tag, typed)
}
