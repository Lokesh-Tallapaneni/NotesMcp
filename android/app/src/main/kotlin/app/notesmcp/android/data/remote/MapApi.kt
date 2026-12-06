package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.remote.dto.GraphDto

/** `GET /map`: the items that have dependencies, and per-project clusters for a large map. */
class MapApi(private val client: ApiClient) {
    /** All linked items, or one project's ([projectId] `none` for items without a project). */
    suspend fun items(projectId: String? = null): AppResult<GraphDto> =
        client.get(Endpoints.MAP, projectId?.let { mapOf("project_id" to it) }.orEmpty(), GraphDto.serializer())

    /** One entry per project, for a map too large to draw. */
    suspend fun clusters(): AppResult<GraphDto> = client.get(Endpoints.MAP_CLUSTERS, strategy = GraphDto.serializer())
}
