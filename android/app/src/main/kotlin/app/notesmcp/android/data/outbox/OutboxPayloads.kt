package app.notesmcp.android.data.outbox

import kotlinx.serialization.Serializable

/** The body of a queued item create. [projectRef] is a real id or the temporary id of a queued project. */
@Serializable
data class ItemPayload(
    val title: String,
    val body: String,
    val projectRef: String?,
    val tags: List<String>,
    val isTask: Boolean
)

/** The body of a queued project or tag create. */
@Serializable
data class NamePayload(val name: String)

/** A call that belongs to a create but is a separate request: setting the due date, the priority or the repeat. */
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
    val force: Boolean = false
)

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
