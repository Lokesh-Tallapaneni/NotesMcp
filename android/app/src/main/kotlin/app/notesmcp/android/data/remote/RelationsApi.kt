package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.remote.dto.ManageDependencyRequestDto
import app.notesmcp.android.data.remote.dto.ManageLinkRequestDto
import app.notesmcp.android.domain.edit.DEFAULT_LINK_TYPE
import kotlinx.serialization.SerializationStrategy
import kotlinx.serialization.json.JsonElement

/** Links between items and the "waits on" edges that make one item depend on another. */
class RelationsApi(private val client: ApiClient) {
    suspend fun addLink(
        fromId: String,
        toId: String
    ): AppResult<Unit> = manageLink("add", fromId, toId, DEFAULT_LINK_TYPE)

    suspend fun removeLink(fromId: String, toId: String, type: String): AppResult<Unit> =
        manageLink("remove", fromId, toId, type)

    private suspend fun manageLink(action: String, fromId: String, toId: String, type: String): AppResult<Unit> =
        postJson(
            Endpoints.LINKS_MANAGE,
            ManageLinkRequestDto.serializer(),
            ManageLinkRequestDto(action, fromId, toId, type)
        )

    /** [blockerId] must be finished before [blockedId] can be. */
    suspend fun addDependency(blockerId: String, blockedId: String): AppResult<Unit> =
        manageDependency("add", blockerId, blockedId)

    suspend fun removeDependency(blockerId: String, blockedId: String): AppResult<Unit> =
        manageDependency("remove", blockerId, blockedId)

    private suspend fun manageDependency(action: String, blockerId: String, blockedId: String): AppResult<Unit> =
        postJson(
            Endpoints.DEPENDENCIES_MANAGE,
            ManageDependencyRequestDto.serializer(),
            ManageDependencyRequestDto(action, blockerId, blockedId)
        )

    private suspend fun <B> postJson(path: String, serializer: SerializationStrategy<B>, body: B): AppResult<Unit> =
        client.post(
            path,
            ApiClient.defaultJson.encodeToString(serializer, body),
            strategy = JsonElement.serializer()
        ).map { }
}
