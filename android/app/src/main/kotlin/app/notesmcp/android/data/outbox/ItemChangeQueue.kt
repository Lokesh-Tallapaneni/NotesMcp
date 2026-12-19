package app.notesmcp.android.data.outbox

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.time.IdGenerator
import app.notesmcp.android.data.local.ItemDao
import app.notesmcp.android.data.local.OutboxDao
import app.notesmcp.android.data.local.OutboxEntity
import app.notesmcp.android.data.local.OutboxState
import app.notesmcp.android.data.local.OutboxType
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.outbox.ChangeKind
import kotlinx.serialization.json.Json

/**
 * Queues changes to items that exist on the server while the phone is offline (spec A10). A later change of the
 * same family to the same item replaces one that has not been sent; the lists show the change at once.
 */
internal class ItemChangeQueue(
    private val outbox: OutboxDao,
    private val items: ItemDao,
    private val transactor: Transactor,
    private val json: Json,
    private val ids: IdGenerator,
    private val newRow: (OutboxType, String, String) -> OutboxEntity
) {
    suspend fun enqueue(itemId: String, action: ItemAction, canWrite: Boolean): AppResult<Unit> {
        val kind = changeKindOf(action)
        val refusal = refusalFor(itemId, kind, canWrite)
        if (refusal != null ||
            kind == null
        ) {
            return AppResult.Failure(refusal ?: AppError.Validation(null, "cannot be queued"))
        }
        val value = (action as? ItemAction.Snooze)?.until ?: (action as? ItemAction.SetDue)?.due
        transactor.run {
            val first = replaceUnsent(itemId, kind)
            val shown = items.getItem(itemId)
            val payload = ItemChangePayload(
                itemId = itemId,
                itemTitle = shown?.title.orEmpty(),
                kind = kind.name,
                value = value,
                previousDone = first?.previousDone ?: shown?.done,
                previousDue = if (first != null) first.previousDue else shown?.dueAt,
                // The version the person saw when they first made this change.
                expectedUpdatedAt = if (first != null) first.expectedUpdatedAt else shown?.updatedAt
            )
            val body = json.encodeToString(ItemChangePayload.serializer(), payload)
            outbox.insert(newRow(OutboxType.ITEM_ACTION, body, LOCAL_PREFIX + ids.newId()))
            showNow(itemId, kind, value)
        }
        return AppResult.Success(Unit)
    }

    private fun refusalFor(itemId: String, kind: ChangeKind?, canWrite: Boolean): AppError? = when {
        !canWrite -> AppError.NotAllowed(AppError.NotAllowed.Reason.READ_ONLY_KEY)
        isLocalRef(itemId) -> AppError.NotAllowed(AppError.NotAllowed.Reason.PENDING_ITEM)
        kind == null -> AppError.Validation(null, "cannot be queued")
        else -> null
    }

    /** Deletes the unsent changes of the same family; returns the oldest, whose "previous" state is the real one. */
    private suspend fun replaceUnsent(itemId: String, kind: ChangeKind): ItemChangePayload? {
        val earlier = outbox.payloadsLike("%\"itemId\":\"$itemId\"%")
            .filter {
                it.type == OutboxType.ITEM_ACTION.name &&
                    it.firstSentAt == null &&
                    it.state != OutboxState.DONE.name
            }
            .map { json.decodeFromString(ItemChangePayload.serializer(), it.payload) to it }
            .filter { familyOf(ChangeKind.valueOf(it.first.kind)) == familyOf(kind) }
        earlier.forEach { outbox.delete(it.second.id) }
        return earlier.firstOrNull()?.first
    }

    private suspend fun showNow(itemId: String, kind: ChangeKind, value: String?) {
        when (kind) {
            ChangeKind.COMPLETE -> items.setDone(itemId, true)
            ChangeKind.REOPEN -> items.setDone(itemId, false)
            ChangeKind.SET_DUE -> items.setDue(itemId, value)
            ChangeKind.CLEAR_DUE -> items.setDue(itemId, null)
            ChangeKind.SNOOZE, ChangeKind.UNSNOOZE -> Unit
        }
    }

    /** A thrown-away queued change puts back what the lists showed before it. */
    suspend fun restoreDisplay(row: OutboxEntity) {
        val change = json.decodeFromString(ItemChangePayload.serializer(), row.payload)
        when (ChangeKind.valueOf(change.kind)) {
            ChangeKind.COMPLETE, ChangeKind.REOPEN -> change.previousDone?.let { items.setDone(change.itemId, it) }
            ChangeKind.SET_DUE, ChangeKind.CLEAR_DUE -> items.setDue(change.itemId, change.previousDue)
            ChangeKind.SNOOZE, ChangeKind.UNSNOOZE -> Unit
        }
    }

    private fun changeKindOf(action: ItemAction): ChangeKind? = when (action) {
        is ItemAction.Complete -> if (action.force) null else ChangeKind.COMPLETE
        ItemAction.Reopen -> ChangeKind.REOPEN
        is ItemAction.Snooze -> ChangeKind.SNOOZE
        ItemAction.Unsnooze -> ChangeKind.UNSNOOZE
        is ItemAction.SetDue -> ChangeKind.SET_DUE
        ItemAction.ClearDue -> ChangeKind.CLEAR_DUE
        else -> null
    }

    /** Complete and reopen undo each other, as do snooze and unsnooze and the two due changes. */
    private fun familyOf(kind: ChangeKind): String = when (kind) {
        ChangeKind.COMPLETE, ChangeKind.REOPEN -> "done"
        ChangeKind.SNOOZE, ChangeKind.UNSNOOZE -> "snooze"
        ChangeKind.SET_DUE, ChangeKind.CLEAR_DUE -> "due"
    }
}

/**
 * This change moved the item to [version]: the item's later queued changes made on the same version move with
 * it, so the phone's own earlier change is never read as a change made elsewhere.
 */
internal suspend fun rebaseQueuedChanges(
    outbox: OutboxDao,
    items: ItemDao,
    json: Json,
    sent: ItemChangePayload,
    version: String
) {
    items.setUpdatedAt(sent.itemId, version)
    val base = sent.expectedUpdatedAt ?: return
    outbox.payloadsLike("%\"itemId\":\"${sent.itemId}\"%")
        .filter { it.type == OutboxType.ITEM_ACTION.name && it.state != OutboxState.DONE.name }
        .forEach { row ->
            val later = json.decodeFromString(ItemChangePayload.serializer(), row.payload)
            if (later.itemId == sent.itemId && later.expectedUpdatedAt == base) {
                val moved = later.copy(expectedUpdatedAt = version)
                outbox.update(row.copy(payload = json.encodeToString(ItemChangePayload.serializer(), moved)))
            }
        }
}
