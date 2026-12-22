package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.remote.dto.LinkRequestDto
import app.notesmcp.android.domain.edit.DEFAULT_LINK_TYPE
import kotlinx.serialization.SerializationStrategy
import kotlinx.serialization.json.JsonElement

/** The link type that makes one item wait on another; the server keeps it as a dependency. */
private const val BLOCKS = "blocks"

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

    /** [blockerId] must be finished before [blockedId] can be: a link of type blocks. */
    suspend fun addDependency(blockerId: String, blockedId: String): AppResult<Unit> =
        postJson(Endpoints.LINKS, LinkRequestDto.serializer(), LinkRequestDto(blockerId, blockedId, BLOCKS))

    suspend fun removeDependency(blockerId: String, blockedId: String): AppResult<Unit> =
        removeLink(blockerId, blockedId, BLOCKS)

    private suspend fun <B> postJson(path: String, serializer: SerializationStrategy<B>, body: B): AppResult<Unit> =
        client.post(
            path,
            ApiClient.defaultJson.encodeToString(serializer, body),
            strategy = JsonElement.serializer()
        ).map { }
}
