package app.notesmcp.android.data.outbox

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.repository.ItemEditor
import app.notesmcp.android.domain.edit.ItemAction
import kotlinx.coroutines.delay

/**
 * Takes back a capture made in quick add. Whatever stage the create is at, the end state is the same: nothing is left
 * behind. An unsent create is dropped; one the server has is archived; one being sent is waited for, then archived.
 */
class CaptureUndo(
    private val outbox: OutboxRepository,
    private val editor: ItemEditor,
    private val pause: suspend (millis: Long) -> Unit = { delay(it) }
) {
    suspend fun undo(localRef: String): AppResult<Unit> {
        repeat(MAX_CHECKS) {
            when (val result = outbox.withdrawCreate(localRef)) {
                is AppResult.Failure -> return result
                is AppResult.Success -> when (val withdrawal = result.value) {
                    Withdrawal.Dropped -> return AppResult.Success(Unit)
                    is Withdrawal.Sent -> return editor.perform(withdrawal.serverId, ItemAction.Archive)
                    Withdrawal.InFlight -> pause(CHECK_EVERY_MS)
                }
            }
        }
        return AppResult.Failure(AppError.NotAllowed(AppError.NotAllowed.Reason.PENDING_ITEM))
    }

    private companion object {
        const val CHECK_EVERY_MS = 500L
        const val MAX_CHECKS = 60
    }
}
