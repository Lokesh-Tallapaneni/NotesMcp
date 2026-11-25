package app.notesmcp.android.domain.outbox

import app.notesmcp.android.domain.model.ItemDetail
import app.notesmcp.android.domain.model.TaskStatus

/**
 * The item as the person left it: the saved copy with their queued changes applied in order, so a task completed
 * offline reads as done at once. Nothing is saved; throwing a change away brings the saved copy back.
 */
fun ItemDetail.withQueued(
    changes: List<QueuedChange>
): ItemDetail = changes.filter { it.itemId == id }.fold(this) { item, change ->
    when (change.kind) {
        ChangeKind.COMPLETE -> item.copy(done = true, status = if (item.isTask) TaskStatus.DONE else item.status)
        ChangeKind.REOPEN -> item.copy(done = false, status = if (item.isTask) TaskStatus.OPEN else item.status)
        ChangeKind.SNOOZE -> item.copy(snoozedUntil = change.value)
        ChangeKind.UNSNOOZE -> item.copy(snoozedUntil = null)
        ChangeKind.SET_DUE -> item.copy(dueAt = change.value)
        ChangeKind.CLEAR_DUE -> item.copy(dueAt = null)
    }
}
