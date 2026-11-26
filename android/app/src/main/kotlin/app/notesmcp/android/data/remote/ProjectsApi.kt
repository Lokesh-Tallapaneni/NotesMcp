package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.remote.dto.MoveProjectRequestDto
import app.notesmcp.android.data.remote.dto.ProjectIdRequestDto
import app.notesmcp.android.data.remote.dto.ProjectListDto
import app.notesmcp.android.data.remote.dto.RenameProjectRequestDto
import app.notesmcp.android.data.remote.dto.UnarchivedProjectDto
import kotlinx.serialization.SerializationStrategy
import kotlinx.serialization.json.JsonElement

/** Changes to the project tree (move, rename, archive, restore) and the archived projects list. */
class ProjectsApi(private val client: ApiClient) {
    suspend fun move(projectId: String, parentId: String?): AppResult<Unit> =
        postJson("projects/move", MoveProjectRequestDto.serializer(), MoveProjectRequestDto(projectId, parentId))

    suspend fun rename(projectId: String, name: String): AppResult<Unit> =
        postJson("projects/rename", RenameProjectRequestDto.serializer(), RenameProjectRequestDto(projectId, name))

    suspend fun archive(projectId: String): AppResult<Unit> =
        postJson("projects/archive", ProjectIdRequestDto.serializer(), ProjectIdRequestDto(projectId))

    /** Restores one project; its archived sub-projects stay archived, and it lands at the top if its parent is gone. */
    suspend fun unarchive(projectId: String): AppResult<UnarchivedProjectDto> = client.post(
        "api/v1/projects/unarchive",
        ApiClient.defaultJson.encodeToString(ProjectIdRequestDto.serializer(), ProjectIdRequestDto(projectId)),
        strategy = UnarchivedProjectDto.serializer()
    )

    /** Every project, archived ones included (one page of [ARCHIVED_PAGE]); the caller keeps the archived. */
    suspend fun withArchived(): AppResult<ProjectListDto> = client.post(
        "api/v1/projects/list",
        """{"limit":$ARCHIVED_PAGE,"offset":0,"include_archived":true}""",
        strategy = ProjectListDto.serializer()
    )

    private suspend fun <B> postJson(path: String, serializer: SerializationStrategy<B>, body: B): AppResult<Unit> =
        client.post(
            "api/v1/$path",
            ApiClient.defaultJson.encodeToString(serializer, body),
            strategy = JsonElement.serializer()
        ).map { }

    private companion object {
        const val ARCHIVED_PAGE = 500
    }
}
