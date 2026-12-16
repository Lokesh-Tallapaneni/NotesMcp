package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.remote.dto.TASKS_SCOPE
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** Saving, renaming and deleting the Tasks page's saved views; the list is read with the other reads. */
class SavedViewsApi(private val client: ApiClient) {
    /** [state] values are strings except the two switches, which the server stores as booleans. */
    suspend fun create(name: String, state: Map<String, String>, idempotencyKey: String): AppResult<Unit> =
        client.post(
            Endpoints.SAVED_VIEWS,
            savedViewBody(name, state, idempotencyKey),
            strategy = JsonElement.serializer()
        ).map { }

    /** A new name only; the view's choices stay. */
    suspend fun rename(id: String, name: String): AppResult<Unit> = client.patch(
        Endpoints.savedView(id),
        buildJsonObject { put("name", name) }.toString(),
        strategy = JsonElement.serializer()
    ).map { }

    suspend fun delete(id: String): AppResult<Unit> =
        client.delete(Endpoints.savedView(id), strategy = JsonElement.serializer()).map { }
}

private val SWITCH_KEYS = setOf("showDone", "mine")

/** The request body for a new saved view; the server refuses a switch sent as text. */
internal fun savedViewBody(name: String, state: Map<String, String>, idempotencyKey: String): String = buildJsonObject {
    put("scope", TASKS_SCOPE)
    put("name", name)
    put("idempotency_key", idempotencyKey)
    put(
        "state",
        buildJsonObject {
            state.forEach { (key, value) ->
                if (key in SWITCH_KEYS) put(key, value == "true") else put(key, value)
            }
        }
    )
}.toString()
