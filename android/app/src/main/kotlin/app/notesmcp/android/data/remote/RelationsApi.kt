package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.remote.dto.DependencyRequestDto
import app.notesmcp.android.data.remote.dto.LinkRequestDto
import app.notesmcp.android.domain.edit.DEFAULT_LINK_TYPE
import kotlinx.serialization.SerializationStrategy
import kotlinx.serialization.json.JsonElement

/** Links between items and the "waits on" edges that make one item depend on another. */
class RelationsApi(private val client: ApiClient) {
    suspend fun addLink(fromId: String, toId: String): AppResult<Unit> =
        postJson(Endpoints.LINKS, LinkRequestDto.serializer(), LinkRequestDto(fromId, toId, DEFAULT_LINK_TYPE))

    suspend fun removeLink(fromId: String, toId: String, type: String): AppResult<Unit> =
        client.delete(
            Endpoints.LINKS,
            listOf("from_item_id" to fromId, "to_item_id" to toId, "link_type" to type),
            JsonElement.serializer()
        ).map { }

    /** [blockerId] must be finished before [blockedId] can be. */
    suspend fun addDependency(blockerId: String, blockedId: String): AppResult<Unit> =
        postJson(Endpoints.DEPENDENCIES, DependencyRequestDto.serializer(), DependencyRequestDto(blockerId, blockedId))

    suspend fun removeDependency(blockerId: String, blockedId: String): AppResult<Unit> =
        delete(Endpoints.dependency(blockerId, blockedId))

    private suspend fun delete(path: String): AppResult<Unit> =
        client.delete(path, strategy = JsonElement.serializer()).map { }

    private suspend fun <B> postJson(path: String, serializer: SerializationStrategy<B>, body: B): AppResult<Unit> =
        client.post(
            path,
            ApiClient.defaultJson.encodeToString(serializer, body),
            strategy = JsonElement.serializer()
        ).map { }
}
