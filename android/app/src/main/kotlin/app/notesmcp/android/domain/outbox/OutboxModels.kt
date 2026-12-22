package app.notesmcp.android.domain.outbox

import app.notesmcp.android.domain.model.Priority

/** A new task or note as the quick-add sheet describes it. [due] is the ISO date-time the server will read. */
data class NewItem(
    val title: String,
    val body: String,
    val isTask: Boolean,
    val projectRef: String?,
    val projectName: String?,
    val tags: List<String>,
    val due: String?,
    val priority: Priority?,
    /** A repeat phrase the server reads ("every week"); only a task repeats. */
    val repeat: String? = null
)

enum class ActionKind { ITEM, PROJECT, TAG, CHANGE, MESSAGE }

/** The changes to an existing item that can wait in the queue while the phone is offline. */
enum class ChangeKind { COMPLETE, REOPEN, SNOOZE, UNSNOOZE, SET_DUE, CLEAR_DUE }

/** One queued change to [itemId]; [value] is the date-time for snooze and due. */
data class QueuedChange(val itemId: String, val kind: ChangeKind, val value: String?)

enum class ActionState { PENDING, SENDING, NEEDS_ATTENTION }

/** Why an action stopped and needs the user. Stored as "CODE" or "CODE:detail". */
sealed interface Problem {
    /** The key may not create things (read-only). */
    data class Scope(val needed: String) : Problem

    /** A rule on the server held the change. */
    data class Refused(val message: String) : Problem

    /** The project the item pointed at no longer exists. */
    data object ProjectGone : Problem

    data object NotFound : Problem

    /** The server already has something under this key with different content. */
    data class Conflict(val message: String) : Problem

    /** The item changed somewhere else after this change was made; it can be applied anyway or discarded. */
    data object ChangedElsewhere : Problem

    data class Invalid(val field: String?, val reason: String) : Problem

    /** The item belongs to a source that cannot be changed from here; sending it again cannot help. */
    data object ReadOnly : Problem

    /** The server failed on it with a status that does not go away by itself (a 500, not a 503). */
    data class ServerFailed(val status: Int) : Problem

    /** It was sent once and the answer was lost, and the server may have forgotten the key by now. */
    data object MaybeExists : Problem

    /** A queued Complete on a task that still waits on [blockerCount] unfinished items; it can be completed anyway. */
    data class Blocked(val blockerCount: Int) : Problem

    /** The server answered in a way sending it again will not change; [detail] says what came back. */
    data class Unexpected(val detail: String) : Problem

    companion object {
        fun encode(problem: Problem): String = when (problem) {
            is Scope -> "SCOPE:${problem.needed}"
            is Refused -> "REFUSED:${problem.message}"
            ProjectGone -> "PROJECT_GONE"
            NotFound -> "NOT_FOUND"
            is Conflict -> "CONFLICT:${problem.message}"
            ChangedElsewhere -> "CHANGED_ELSEWHERE"
            is Invalid -> "INVALID:${problem.field.orEmpty()}:${problem.reason}"
            MaybeExists -> "MAYBE_EXISTS"
            ReadOnly -> "READ_ONLY"
            is ServerFailed -> "SERVER:${problem.status}"
            is Blocked -> "BLOCKED:${problem.blockerCount}"
            is Unexpected -> "UNEXPECTED:${problem.detail}"
        }

        private val withoutDetail: Map<String, Problem> by lazy {
            listOf(ProjectGone, NotFound, MaybeExists, ReadOnly, ChangedElsewhere).associateBy { encode(it) }
        }

        private val withDetail: Map<String, (String) -> Problem?> = mapOf(
            "SCOPE" to ::Scope,
            "REFUSED" to ::Refused,
            "CONFLICT" to ::Conflict,
            "INVALID" to
                { detail -> Invalid(detail.substringBefore(':').ifBlank { null }, detail.substringAfter(':', "")) },
            "SERVER" to { detail -> detail.toIntOrNull()?.let(::ServerFailed) },
            "BLOCKED" to { detail -> Blocked(detail.toIntOrNull() ?: 0) },
            "UNEXPECTED" to ::Unexpected
        )

        fun decode(text: String?): Problem? {
            if (text.isNullOrBlank()) return null
            val code = text.substringBefore(':')
            return withDetail[code]?.invoke(text.substringAfter(':', "")) ?: withoutDetail[code]
        }
    }
}

/** Why an action waits to be tried again by itself; stored as "WAIT:CODE" while it waits. */
enum class WaitReason {
    /** No connection. */
    OFFLINE,

    /** The server did not answer in time. */
    SERVER_SLOW,

    /** The server asked for a pause (rate limit). */
    SERVER_BUSY,

    /** A gateway or the server is down for now (502, 503, 504). */
    SERVER_UNAVAILABLE;

    fun encode(): String = "$PREFIX$name"

    companion object {
        private const val PREFIX = "WAIT:"

        fun decode(text: String?): WaitReason? =
            text?.takeIf { it.startsWith(PREFIX) }?.let { code ->
                entries.firstOrNull {
                    it.name ==
                        code.removePrefix(PREFIX)
                }
            }
    }
}

/** One waiting action in the queue screen. */
data class OutboxAction(
    val id: Long,
    val kind: ActionKind,
    val title: String,
    val localRef: String,
    val state: ActionState,
    val problem: Problem?,
    val attempts: Int,
    /** True when a request for it already left the phone, so sending it again could make a duplicate. */
    val sentBefore: Boolean,
    /** Set for a queued change to an existing item. */
    val change: QueuedChange? = null,
    /** Why a pending action waits to be tried again, when an attempt already failed. */
    val waiting: WaitReason? = null
)

/** What "Check" found out about an action that may already exist on the server. */
enum class CheckOutcome { FOUND_ON_SERVER, NOT_FOUND }
