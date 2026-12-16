package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.errorOrNull
import app.notesmcp.android.data.remote.NotesApi

/** Reviewing the changes other keys made (spec 9.2). Online only, and the key must be able to write. */
interface ChangeReviewer {
    suspend fun accept(changeId: Long): AppResult<Unit>

    /** Undoes the change on the item. */
    suspend fun revert(changeId: Long): AppResult<Unit>

    /** Puts an undone change back on the item (the Undo in the "Undone" toast); it waits in Review again. */
    suspend fun restore(changeId: Long): AppResult<Unit>

    suspend fun acceptAll(): AppResult<Unit>
}

class DefaultChangeReviewer(
    private val api: NotesApi,
    private val canWrite: () -> Boolean,
    private val isOnline: () -> Boolean,
    private val afterReview: suspend (reverted: Boolean) -> Unit
) : ChangeReviewer {
    override suspend fun accept(
        changeId: Long
    ): AppResult<Unit> = guarded(reverted = false) { api.acceptChange(changeId) }

    override suspend fun revert(changeId: Long): AppResult<Unit> = guarded(reverted = true) {
        api.revertChange(changeId)
    }

    override suspend fun restore(changeId: Long): AppResult<Unit> = guarded(reverted = true) {
        api.restoreChange(changeId)
    }

    override suspend fun acceptAll(): AppResult<Unit> = guarded(reverted = false) { api.acceptAllChanges() }

    private suspend fun guarded(reverted: Boolean, call: suspend () -> AppResult<Unit>): AppResult<Unit> {
        val refusal = when {
            !canWrite() -> AppError.NotAllowed(AppError.NotAllowed.Reason.READ_ONLY_KEY)
            !isOnline() -> AppError.NotAllowed(AppError.NotAllowed.Reason.OFFLINE)
            else -> null
        }
        if (refusal != null) return AppResult.Failure(refusal)
        val result = call()
        // Already reviewed elsewhere is not a failure for the user: the list is simply refreshed.
        val error = result.errorOrNull()
        if (error == null || error is AppError.AlreadyReviewed || error is AppError.Conflict) afterReview(reverted)
        return result
    }
}
