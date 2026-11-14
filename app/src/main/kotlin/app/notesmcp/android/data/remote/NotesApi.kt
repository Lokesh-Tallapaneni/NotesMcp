package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.remote.dto.ApiHealthDto
import app.notesmcp.android.data.remote.dto.ConnectedKeysDto
import app.notesmcp.android.data.remote.dto.HealthDto
import app.notesmcp.android.data.remote.dto.ItemPageDto
import app.notesmcp.android.data.remote.dto.NavCountsDto
import app.notesmcp.android.data.remote.dto.ProjectListDto
import app.notesmcp.android.data.remote.dto.SourceListDto
import app.notesmcp.android.data.remote.dto.TagListDto
import app.notesmcp.android.data.remote.dto.TaskListDto
import app.notesmcp.android.data.remote.dto.TodayDto
import app.notesmcp.android.data.remote.dto.WhoamiDto

/** The server's read calls, one function per endpoint. Paths are relative to the API prefix. */
class NotesApi(private val client: ApiClient) {
    suspend fun health(): AppResult<HealthDto> =
        client.get("health", strategy = HealthDto.serializer(), authenticated = false)

    suspend fun apiHealth(): AppResult<ApiHealthDto> =
        client.get("api/v1/health", strategy = ApiHealthDto.serializer())

    suspend fun connectedKeys(): AppResult<ConnectedKeysDto> =
        client.get("api/v1/agents/connected-keys", strategy = ConnectedKeysDto.serializer())

    suspend fun whoami(): AppResult<WhoamiDto> =
        client.get("api/v1/agents/whoami", strategy = WhoamiDto.serializer())

    suspend fun navCounts(): AppResult<NavCountsDto> =
        client.get("api/v1/nav/counts", strategy = NavCountsDto.serializer())

    suspend fun today(): AppResult<TodayDto> =
        client.get("api/v1/today/view", strategy = TodayDto.serializer())

    suspend fun tasks(includeDone: Boolean = false): AppResult<TaskListDto> =
        client.get(
            "api/v1/tasks/view",
            mapOf("include_done" to includeDone.toString()),
            TaskListDto.serializer()
        )

    suspend fun findItems(
        cursor: String? = null,
        limit: Int = PAGE_SIZE,
        isTask: Boolean? = null
    ): AppResult<ItemPageDto> {
        val query = buildMap {
            put("limit", limit.toString())
            cursor?.let { put("cursor", it) }
            isTask?.let { put("is_task", it.toString()) }
        }
        return client.get("api/v1/queries/find-items", query, ItemPageDto.serializer())
    }

    suspend fun projects(): AppResult<ProjectListDto> =
        client.post("api/v1/projects/list", strategy = ProjectListDto.serializer())

    suspend fun tags(): AppResult<TagListDto> =
        client.post("api/v1/tags/list", strategy = TagListDto.serializer())

    suspend fun sources(): AppResult<SourceListDto> =
        client.get("api/v1/sources", strategy = SourceListDto.serializer())

    companion object {
        const val PAGE_SIZE = 50
    }
}
