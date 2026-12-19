package app.notesmcp.android.core.result

/** Every failure the app can show, mapped in one place (data.remote) from HTTP status codes and exceptions. */
sealed interface AppError {
    /** No network, or the server could not be reached. */
    data object Offline : AppError

    /** The server was asked but did not answer in time (a read or call timeout): slow or stuck, not offline. */
    data object ServerNotAnswering : AppError

    /** The server answered with 5xx; [code] and [message] are its own when it sent them (none from a proxy). */
    data class ServerTrouble(val status: Int, val code: String = "", val message: String = "") : AppError

    /** 401: the key is missing, invalid or revoked. */
    data object Unauthorized : AppError

    /** 403 for a scope the key lacks; [neededScope] is read, write or admin. */
    data class Forbidden(val neededScope: String) : AppError

    /** 403 for something other than scope, such as an agent rule holding the change. */
    data class Refused(val code: String, val message: String) : AppError

    /** 404 for an item or project that no longer exists. */
    data object NotFound : AppError

    /** 404 for a route the server does not have (an older or different server). */
    data object RouteMissing : AppError

    /** 409: the server refused a conflicting change. */
    data class Conflict(val message: String) : AppError

    /** 409 already_reviewed: someone reviewed this change first, so there is nothing left to do. */
    data object AlreadyReviewed : AppError

    /** 409: the item waits on [blockerCount] unfinished items; completing it needs force. */
    data class Blocked(val blockerCount: Int) : AppError

    /** 409: the change would make items wait on each other. */
    data object Cycle : AppError

    /** 400 read_only: the item belongs to a source that cannot be changed from here. */
    data object ReadOnlyItem : AppError

    /** A source sync answered but did not sync: [outcome] is the server's word, [reason] its error if it gave one. */
    data class SyncFailed(val outcome: String, val reason: String?) : AppError

    /** 400/422: the server rejected a field. */
    data class Validation(val field: String?, val reason: String) : AppError {
        /** A fragment ("must not be empty") needs its field; a full sentence is shown as is, as the server sends it. */
        val namesField: Boolean get() = this.field?.isNotBlank() == true && !isSentence(reason)

        private fun isSentence(text: String): Boolean =
            text.firstOrNull()?.isUpperCase() == true && text.trimEnd().endsWith('.')
    }

    /** 422: a record write broke the type's rules; the server lists every break, so the form shows them all. */
    data class RecordRejected(val errors: List<RecordRuleError>) : AppError

    /** 429: wait [retryAfterSeconds] before trying again. */
    data class RateLimited(val retryAfterSeconds: Long) : AppError

    /** A file or request is larger than the server accepts ([limitBytes]), so it was not sent or kept. */
    data class TooLarge(val limitBytes: Long) : AppError

    /** The response was not the shape the app expects. */
    data class BadResponse(val detail: String) : AppError

    /** A local rule refused the action (for example an edit while offline). */
    data class NotAllowed(val reason: Reason) : AppError {
        enum class Reason { OFFLINE, READ_ONLY_KEY, ADMIN_REQUIRED, PENDING_ITEM }
    }

    /** An unexpected failure; [cause] is kept for logs only and never shown. */
    data class Unknown(val cause: Throwable) : AppError
}

/**
 * The server refused because the copy here is out of date: changed there (409) or gone (404). Nothing was written,
 * but what this phone shows should be read again.
 */
val AppError.meansStaleCopy: Boolean get() = this is AppError.Conflict || this == AppError.NotFound
