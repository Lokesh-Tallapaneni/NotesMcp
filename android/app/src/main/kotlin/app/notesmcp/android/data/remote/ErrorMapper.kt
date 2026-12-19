package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.RecordRuleError
import app.notesmcp.android.data.remote.dto.ErrorBodyDto
import java.io.IOException
import java.io.InterruptedIOException
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull

private const val DEFAULT_RETRY_SECONDS = 30L
private const val SERVER_ERROR_FROM = 500
private val lenientJson = Json { ignoreUnknownKeys = true }

/** Turns an HTTP status and body, or a thrown exception, into one [AppError]. This is the only such mapping. */
object ErrorMapper {
    fun fromResponse(status: Int, body: String, retryAfter: String?): AppError = when {
        status == HTTP_TOO_MANY -> AppError.RateLimited(retryAfter?.toLongOrNull() ?: DEFAULT_RETRY_SECONDS)
        status == HTTP_NOT_IMPLEMENTED -> clientError(status, parseBody(body))
        status >= SERVER_ERROR_FROM -> parseBody(body).let { AppError.ServerTrouble(status, it.code, it.message) }
        else -> clientError(status, parseBody(body))
    }

    /** Why one item of a bulk call did not change, from its error code and message. */
    fun fromItemError(code: String, message: String): AppError = when (code) {
        "read_only" -> AppError.ReadOnlyItem
        "blocked_by_dependencies" -> AppError.Blocked(0)
        "not_found" -> AppError.NotFound
        "time_budget", "ratelimit_floor" -> AppError.RateLimited(DEFAULT_RETRY_SECONDS)
        "not_a_task" -> AppError.Validation(null, message)
        else -> AppError.Refused(code, message)
    }

    fun fromException(error: Throwable): AppError = when (error) {
        // A timeout (SocketTimeoutException is one) means the server was slow, not that the phone is offline.
        is InterruptedIOException -> AppError.ServerNotAnswering
        is IOException -> AppError.Offline
        is SerializationException -> AppError.BadResponse(error.message.orEmpty())
        else -> AppError.Unknown(error)
    }

    /** A 404 without one of our codes comes from a server (or proxy) that lacks the route. */
    private fun notFound(body: ErrorBodyDto): AppError =
        if (body.code.isEmpty() || body.code == "route_not_found") AppError.RouteMissing else AppError.NotFound

    private fun clientError(status: Int, body: ErrorBodyDto): AppError = when (status) {
        HTTP_UNAUTHORIZED -> AppError.Unauthorized
        HTTP_FORBIDDEN -> forbidden(body)
        HTTP_NOT_FOUND -> notFound(body)
        HTTP_CONFLICT -> conflict(body)
        HTTP_PRECONDITION_FAILED -> AppError.Conflict(body.message)
        HTTP_BAD_REQUEST, HTTP_UNPROCESSABLE -> validation(body)
        HTTP_NOT_IMPLEMENTED -> AppError.Refused(body.code, body.message)
        // A method this server does not take for the path: it is older or newer than the app.
        HTTP_METHOD_NOT_ALLOWED -> AppError.RouteMissing
        HTTP_TOO_LARGE -> tooLarge(status, body)
        else -> AppError.BadResponse("HTTP $status")
    }

    /** The server names its request limit; a proxy's own 413 does not, and says nothing the app can show. */
    private fun tooLarge(status: Int, body: ErrorBodyDto): AppError =
        (body.details["limit_bytes"] as? JsonPrimitive)?.contentOrNull?.toLongOrNull()
            ?.let { AppError.TooLarge(it) }
            ?: AppError.BadResponse("HTTP $status")

    private fun conflict(body: ErrorBodyDto): AppError = when (body.code) {
        "read_only" -> AppError.ReadOnlyItem
        "source_not_configured" -> AppError.Refused(body.code, body.message)
        "blocked_by_dependencies" ->
            AppError.Blocked((body.details["blocker_ids"] as? JsonArray)?.size ?: 0)
        "cycle_detected" -> AppError.Cycle
        "already_reviewed" -> AppError.AlreadyReviewed
        else -> AppError.Conflict(body.message)
    }

    private fun forbidden(body: ErrorBodyDto): AppError {
        if (body.code != "insufficient_scope") return AppError.Refused(body.code, body.message)
        val needed = (body.details["needed"] as? JsonPrimitive)?.contentOrNull ?: "write"
        return AppError.Forbidden(needed)
    }

    private fun validation(body: ErrorBodyDto): AppError {
        if (body.code == "record_invalid") recordErrors(body)?.let { return AppError.RecordRejected(it) }
        val field = (body.details["field"] as? JsonPrimitive)?.contentOrNull
        val reason = (body.details["reason"] as? JsonPrimitive)?.contentOrNull ?: body.message
        return AppError.Validation(field, reason)
    }

    /** The list a rejected record write carries in `details.errors`; null when the answer has none. */
    private fun recordErrors(body: ErrorBodyDto): List<RecordRuleError>? = ruleErrors(body.details)

    /** The rule breaks in an error's [details] (a write's answer, or one row of a batch); null when none. */
    fun ruleErrors(details: Map<String, JsonElement>): List<RecordRuleError>? =
        (details["errors"] as? JsonArray)?.mapNotNull { (it as? JsonObject)?.let(::ruleError) }
            ?.takeIf { it.isNotEmpty() }

    /** One rule break in the shape every record answer uses (a rejected write, a stored record's violations). */
    fun ruleError(item: JsonObject) = RecordRuleError(
        path = item.text("path").orEmpty(),
        rule = item.text("rule").orEmpty(),
        expected = item.text("expected"),
        received = item.text("received"),
        options = (item["options"] as? JsonArray).orEmpty().mapNotNull { (it as? JsonPrimitive)?.contentOrNull }
    )

    private fun JsonObject.text(key: String): String? = (this[key] as? JsonPrimitive)?.contentOrNull

    /** Every server error is `{code, message, details}`; anything else (a proxy page) reads as empty. */
    private fun parseBody(body: String): ErrorBodyDto = try {
        lenientJson.decodeFromString(ErrorBodyDto.serializer(), body)
    } catch (_: SerializationException) {
        ErrorBodyDto()
    } catch (_: IllegalArgumentException) {
        ErrorBodyDto()
    }

    private const val HTTP_BAD_REQUEST = 400
    private const val HTTP_UNAUTHORIZED = 401
    private const val HTTP_FORBIDDEN = 403
    private const val HTTP_NOT_FOUND = 404
    private const val HTTP_METHOD_NOT_ALLOWED = 405
    private const val HTTP_CONFLICT = 409
    private const val HTTP_PRECONDITION_FAILED = 412
    private const val HTTP_TOO_LARGE = 413
    private const val HTTP_UNPROCESSABLE = 422
    private const val HTTP_TOO_MANY = 429
    private const val HTTP_NOT_IMPLEMENTED = 501
}
