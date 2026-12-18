package app.notesmcp.android.data.outbox

import app.notesmcp.android.data.local.OutboxEntity
import app.notesmcp.android.data.local.OutboxState
import app.notesmcp.android.data.local.OutboxType
import app.notesmcp.android.domain.outbox.ActionKind
import app.notesmcp.android.domain.outbox.ActionState
import app.notesmcp.android.domain.outbox.ChangeKind
import app.notesmcp.android.domain.outbox.OutboxAction
import app.notesmcp.android.domain.outbox.Problem
import app.notesmcp.android.domain.outbox.QueuedChange
import app.notesmcp.android.domain.outbox.WaitReason
import kotlinx.serialization.json.Json

/** What the "Waiting to send" screen and the item overlay read from a stored outbox row. */
internal fun OutboxEntity.toAction(json: Json): OutboxAction {
    val row = this
    val kind = when (OutboxType.valueOf(row.type)) {
        OutboxType.CREATE_ITEM -> ActionKind.ITEM
        OutboxType.CREATE_PROJECT -> ActionKind.PROJECT
        OutboxType.CREATE_TAG -> ActionKind.TAG
        OutboxType.ITEM_ACTION -> ActionKind.CHANGE
        OutboxType.AGENT_POST -> ActionKind.MESSAGE
    }
    val change = if (kind == ActionKind.CHANGE) {
        json.decodeFromString(ItemChangePayload.serializer(), row.payload)
    } else {
        null
    }
    val title = change?.itemTitle ?: titleOf(kind, row.payload, json)
    return OutboxAction(
        id = row.id,
        kind = kind,
        title = title,
        localRef = row.localRef,
        state = ActionState.valueOf(row.state.takeIf { it != OutboxState.DONE.name } ?: OutboxState.PENDING.name),
        problem = Problem.decode(row.lastError),
        attempts = row.attempts,
        sentBefore = row.firstSentAt != null,
        change = change?.let { QueuedChange(it.itemId, ChangeKind.valueOf(it.kind), it.value) },
        waiting = WaitReason.decode(row.lastError)
    )
}

/** What the queue calls a create: the item's title, the project or tag name, or "chat: message". */
private fun titleOf(kind: ActionKind, payload: String, json: Json): String = when (kind) {
    ActionKind.ITEM -> json.decodeFromString(ItemPayload.serializer(), payload).title
    ActionKind.MESSAGE -> json.decodeFromString(AgentPostPayload.serializer(), payload).let {
        "${it.chatTitle}: ${it.body}"
    }
    ActionKind.PROJECT, ActionKind.TAG -> json.decodeFromString(NamePayload.serializer(), payload).name
    ActionKind.CHANGE -> ""
}
