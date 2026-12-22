package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.remote.dto.BulkResultDto
import app.notesmcp.android.domain.edit.ItemAction
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray

/** The server's name for an action on many items, and the fields it needs. */
data class BulkAction(val name: String, val fields: Map<String, JsonElement> = emptyMap())

/** One action on many items in one call; the answer has a result per item (changed, or why not). */
class BulkApi(private val client: ApiClient) {
    suspend fun apply(ids: List<String>, action: BulkAction): AppResult<BulkResultDto> {
        val body = buildJsonObject {
            put("action", action.name)
            putJsonArray("ids") { ids.forEach { add(JsonPrimitive(it)) } }
            action.fields.forEach { (name, value) -> put(name, value) }
        }
        return client.post(Endpoints.ITEMS_BULK, body.toString(), strategy = BulkResultDto.serializer())
    }
}

/** The bulk form of an item action, or null when it has none (it then goes item by item). */
fun ItemAction.bulkAction(): BulkAction? = when (this) {
    is ItemAction.Complete -> if (force) null else BulkAction("complete")
    ItemAction.Reopen -> BulkAction("reopen")
    is ItemAction.Snooze -> BulkAction("snooze", mapOf("until" to JsonPrimitive(until)))
    ItemAction.Unsnooze -> BulkAction("wake")
    ItemAction.Archive -> BulkAction("archive")
    ItemAction.Restore -> BulkAction("restore")
    is ItemAction.SetDue -> BulkAction("set_due", mapOf("due" to JsonPrimitive(due)))
    ItemAction.ClearDue -> BulkAction("set_due", mapOf("due" to JsonNull))
    ItemAction.Pin -> BulkAction("pin")
    ItemAction.Unpin -> BulkAction("unpin")
    is ItemAction.SetPriority -> BulkAction(
        "set_priority",
        mapOf(
            "priority" to (level?.name?.lowercase()?.let(::JsonPrimitive) ?: JsonNull)
        )
    )
    is ItemAction.SetPlan -> BulkAction(
        "plan",
        mapOf("plan" to (day?.let(::JsonPrimitive) ?: JsonNull), "plan_evening" to JsonPrimitive(evening))
    )
    is ItemAction.MoveToProject -> BulkAction(
        "move",
        mapOf(
            "project_id" to (projectId?.let(::JsonPrimitive) ?: JsonNull)
        )
    )
    is ItemAction.AddTag -> tagAction("add_tags", name)
    is ItemAction.RemoveTag -> tagAction("remove_tags", name)
    else -> null
}

private fun tagAction(field: String, name: String): BulkAction? {
    val tag = name.trim().removePrefix("#").trim()
    return if (tag.isEmpty()) null else BulkAction("tag", mapOf(field to JsonArray(listOf(JsonPrimitive(tag)))))
}
