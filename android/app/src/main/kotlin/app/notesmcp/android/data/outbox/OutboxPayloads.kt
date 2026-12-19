package app.notesmcp.android.data.outbox

import app.notesmcp.android.data.remote.dto.ClearableField
import app.notesmcp.android.data.remote.dto.ItemPatchDto
import app.notesmcp.android.domain.outbox.ChangeKind
import kotlinx.serialization.Serializable

/** The body of a queued item create. [projectRef] is a real id or the temporary id of a queued project. */
@Serializable
data class ItemPayload(
    val title: String,
    val body: String,
    val projectRef: String?,
    val tags: List<String>,
    val isTask: Boolean,
    val due: String? = null,
    val priority: String? = null,
    val repeat: String? = null
)

/** The body of a queued project or tag create. */
@Serializable
data class NamePayload(val name: String)

/**
 * A call sent after a create: the due date, priority or repeat of a create queued by a build that sent them
 * separately. New creates carry them in [ItemPayload], so their list is empty.
 */
@Serializable
data class FollowUp(val kind: String, val value: String, val done: Boolean = false) {
    companion object {
        const val DUE = "due"
        const val PRIORITY = "priority"
        const val REPEAT = "repeat"
    }
}

/**
 * A change to an item that already exists on the server, queued while offline. [kind] is a [ChangeKind] name.
 * [previousDone] and [previousDue] remember what the phone showed before, so throwing the change away puts it back.
 */
@Serializable
data class ItemChangePayload(
    val itemId: String,
    val itemTitle: String,
    val kind: String,
    val value: String? = null,
    val previousDone: Boolean? = null,
    val previousDue: String? = null,
    /** A Complete the person chose to send although the task still waits on other items. */
    val force: Boolean = false,
    /**
     * The item's version this change was made on, sent as the precondition so a late replay cannot overwrite what
     * changed since; null for rows queued before it was kept, and after "Apply anyway".
     */
    val expectedUpdatedAt: String? = null
)

/** The PATCH that carries this change, with the version it was made on. */
internal fun ItemChangePayload.toPatch(): ItemPatchDto = when (ChangeKind.valueOf(kind)) {
    ChangeKind.COMPLETE -> ItemPatchDto(done = true, force = true.takeIf { force })
    ChangeKind.REOPEN -> ItemPatchDto(done = false)
    ChangeKind.SNOOZE -> ItemPatchDto(snoozedUntil = value.orEmpty())
    ChangeKind.UNSNOOZE -> ItemPatchDto(clear = setOf(ClearableField.SNOOZE))
    ChangeKind.SET_DUE -> ItemPatchDto(due = value)
    ChangeKind.CLEAR_DUE -> ItemPatchDto(clear = setOf(ClearableField.DUE))
}.copy(expectedUpdatedAt = expectedUpdatedAt)

/** A message to an agent chat, written on the phone; [chatTitle] names the chat in the queue. */
@Serializable
data class AgentPostPayload(
    val chatId: String,
    val chatTitle: String,
    val body: String,
    val replyTo: String? = null,
    /** Agents picked from the @ menu, by prefix; absent in posts queued before this field. */
    val mentions: List<String> = emptyList()
)

const val LOCAL_PREFIX = "local:"

fun isLocalRef(id: String?): Boolean = id != null && id.startsWith(LOCAL_PREFIX)
