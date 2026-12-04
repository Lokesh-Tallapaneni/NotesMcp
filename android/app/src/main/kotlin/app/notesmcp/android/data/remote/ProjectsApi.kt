package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.remote.dto.ManageProjectRequestDto
import app.notesmcp.android.data.remote.dto.ProjectIdRequestDto
import app.notesmcp.android.data.remote.dto.ProjectListDto
import app.notesmcp.android.data.remote.dto.UnarchivedProjectDto
import kotlinx.serialization.SerializationStrategy
import kotlinx.serialization.json.JsonElement

/** Changes to the project tree (move, rename, archive, restore) and the archived projects list. */
class ProjectsApi(private val client: ApiClient) {
    /** A null [parentId] is left out of the body, which the server reads as the top level. */
    suspend fun move(projectId: String, parentId: String?): AppResult<Unit> =
        manage(ManageProjectRequestDto("move", projectId = projectId, parentId = parentId))

    suspend fun rename(projectId: String, name: String): AppResult<Unit> =
        manage(ManageProjectRequestDto("rename", projectId = projectId, name = name))

    suspend fun archive(projectId: String): AppResult<Unit> =
        manage(ManageProjectRequestDto("archive", projectId = projectId))

    private suspend fun manage(body: ManageProjectRequestDto): AppResult<Unit> =
        postJson(Endpoints.PROJECTS_MANAGE, ManageProjectRequestDto.serializer(), body)

    /** Restores one project; its archived sub-projects stay archived, and it lands at the top if its parent is gone. */
    suspend fun unarchive(projectId: String): AppResult<UnarchivedProjectDto> = client.post(
        Endpoints.PROJECTS_UNARCHIVE,
        ApiClient.defaultJson.encodeToString(ProjectIdRequestDto.serializer(), ProjectIdRequestDto(projectId)),
        strategy = UnarchivedProjectDto.serializer()
    )

    /** Every project, archived ones included (one page of [ARCHIVED_PAGE]); the caller keeps the archived. */
    suspend fun withArchived(): AppResult<ProjectListDto> = client.get(
        Endpoints.PROJECTS,
        mapOf("limit" to ARCHIVED_PAGE.toString(), "offset" to "0", "include_archived" to "true"),
        ProjectListDto.serializer()
    )

    private suspend fun <B> postJson(path: String, serializer: SerializationStrategy<B>, body: B): AppResult<Unit> =
        client.post(
            path,
            ApiClient.defaultJson.encodeToString(serializer, body),
            strategy = JsonElement.serializer()
        ).map { }

    private companion object {
        const val ARCHIVED_PAGE = 500
    }
}
