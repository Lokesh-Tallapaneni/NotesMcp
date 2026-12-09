package app.notesmcp.android.data.remote.dto

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject

/** The answer to a bulk call: one result per item. */
@Serializable
data class BulkResultDto(val matched: Int, val applied: Int, val skipped: Int, val results: List<BulkItemResultDto>)

/** One item: changed ([previous] is the field's value before) or not ([error] says why). */
@Serializable
data class BulkItemResultDto(
    val id: String,
    val source: String = "",
    val ok: Boolean,
    val error: BulkItemErrorDto? = null,
    val previous: JsonObject? = null
)

@Serializable
data class BulkItemErrorDto(val code: String, val message: String = "", val details: JsonObject? = null)
