package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.mapper.toLevel
import app.notesmcp.android.data.remote.TreeApi
import app.notesmcp.android.domain.model.TreeLevel

/** The Tree a level at a time; levels are not saved (the whole tree, saved, stays the offline fallback). */
class TreeRepository(private val api: TreeApi) {
    /** The next page of a level ([previous] null: the first), joined to what was read before. */
    suspend fun level(parentId: String?, loose: Boolean, previous: TreeLevel? = null): AppResult<TreeLevel> =
        api.level(parentId, loose, previous?.nextCursor).map { it.toLevel(previous) }

    /** A level read again from its start, page after page until it holds [atLeast] items or ends. */
    suspend fun levelAgain(parentId: String?, loose: Boolean, atLeast: Int): AppResult<TreeLevel> {
        var result = level(parentId, loose)
        while (true) {
            val read = (result as? AppResult.Success)?.value ?: return result
            if (read.nodes.size >= atLeast || read.nextCursor == null) return result
            result = level(parentId, loose, read)
        }
    }
}
