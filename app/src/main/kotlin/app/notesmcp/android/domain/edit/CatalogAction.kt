package app.notesmcp.android.domain.edit

import app.notesmcp.android.domain.task.TaskQuery

/** A change to a project or a tag (not to one item). Online only, and the key must be able to write. */
sealed interface CatalogAction {
    data class RenameProject(val projectId: String, val name: String) : CatalogAction

    data class ArchiveProject(val projectId: String) : CatalogAction

    data class RenameTag(val name: String, val newName: String) : CatalogAction

    /** Moves every use of [name] to the existing tag [into]. */
    data class MergeTag(val name: String, val into: String) : CatalogAction

    data class DeleteTag(val name: String) : CatalogAction

    /** Saves the Tasks choices in [query] under [name]; the web shows the same view. */
    data class SaveView(val name: String, val query: TaskQuery) : CatalogAction

    data class DeleteView(val id: String) : CatalogAction
}
