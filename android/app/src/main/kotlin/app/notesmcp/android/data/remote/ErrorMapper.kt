package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.RecordRuleError
import app.notesmcp.android.data.remote.dto.ErrorBodyDto
import java.io.IOException
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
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
        status >= SERVER_ERROR_FROM -> AppError.ServerTrouble(status)
        else -> clientError(status, parseBody(body))
    }

    fun fromException(error: Throwable): AppError = when (error) {
        is IOException -> AppError.Offline
        is SerializationException -> AppError.BadResponse(error.message.orEmpty())
        else -> AppError.Unknown(error)
    }

    private fun clientError(status: Int, body: ErrorBodyDto): AppError = when (status) {
        HTTP_UNAUTHORIZED -> AppError.Unauthorized
        HTTP_FORBIDDEN -> forbidden(body)
        HTTP_NOT_FOUND -> if (body.code == "not_found") AppError.NotFound else AppError.RouteMissing
        HTTP_CONFLICT -> conflict(body)
        HTTP_BAD_REQUEST -> if (body.code == "read_only") AppError.ReadOnlyItem else validation(body)
        HTTP_UNPROCESSABLE -> validation(body)
        else -> AppError.BadResponse("HTTP $status")
    }

    private fun conflict(body: ErrorBodyDto): AppError = when (body.code) {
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
        recordErrors(body)?.let { return AppError.RecordRejected(it) }
        val field = (body.details["field"] as? JsonPrimitive)?.contentOrNull
        val reason = (body.details["reason"] as? JsonPrimitive)?.contentOrNull ?: body.message
        return AppError.Validation(field, reason)
    }

    /** The list a rejected record write carries in `details.errors`; null when the answer has none. */
    private fun recordErrors(body: ErrorBodyDto): List<RecordRuleError>? =
        (body.details["errors"] as? JsonArray)?.mapNotNull { (it as? JsonObject)?.let(::recordError) }
            ?.takeIf { it.isNotEmpty() }

    private fun recordError(item: JsonObject) = RecordRuleError(
        path = item.text("path").orEmpty(),
        rule = item.text("rule").orEmpty(),
        expected = item.text("expected"),
        received = item.text("received"),
        options = (item["options"] as? JsonArray).orEmpty().mapNotNull { (it as? JsonPrimitive)?.contentOrNull }
    )

    private fun JsonObject.text(key: String): String? = (this[key] as? JsonPrimitive)?.contentOrNull

    private fun parseBody(body: String): ErrorBodyDto = try {
        lenientJson.decodeFromString(ErrorBodyDto.serializer(), body).let { it.copy(message = readableMessage(it)) }
    } catch (_: SerializationException) {
        ErrorBodyDto()
    } catch (_: IllegalArgumentException) {
        ErrorBodyDto()
    }

    /** The message the server gave, whichever of its three shapes carried it. */
    private fun readableMessage(body: ErrorBodyDto): String =
        body.message.ifBlank { body.error.orEmpty() }.ifBlank { detailText(body.detail) }

    private fun detailText(detail: kotlinx.serialization.json.JsonElement?): String = when (detail) {
        is JsonPrimitive -> detail.contentOrNull.orEmpty()
        is JsonArray -> detail.firstNotNullOfOrNull { (it as? kotlinx.serialization.json.JsonObject)?.get("msg") }
            .let { (it as? JsonPrimitive)?.contentOrNull.orEmpty() }
        else -> ""
    }

    private const val HTTP_BAD_REQUEST = 400
    private const val HTTP_UNAUTHORIZED = 401
    private const val HTTP_FORBIDDEN = 403
    private const val HTTP_NOT_FOUND = 404
    private const val HTTP_CONFLICT = 409
    private const val HTTP_UNPROCESSABLE = 422
    private const val HTTP_TOO_MANY = 429
}
