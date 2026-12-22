package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.remote.dto.ProjectListDto
import app.notesmcp.android.data.remote.dto.UnarchivedProjectDto
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject

/** Changes to the project tree (move, rename, target, archive, restore) and the archived projects list. */
class ProjectsApi(private val client: ApiClient) {
    /** A null [parentId] is sent as null, which moves the project to the top level. */
    suspend fun move(projectId: String, parentId: String?): AppResult<Unit> =
        update(projectId, buildJsonObject { put("parent_id", parentId?.let(::JsonPrimitive) ?: JsonNull) })

    suspend fun rename(projectId: String, name: String): AppResult<Unit> =
        update(projectId, buildJsonObject { put("name", JsonPrimitive(name)) })

    /** [target] is a date or words ("end of next month") the server reads; null clears it. */
    suspend fun setTarget(projectId: String, target: String?): AppResult<Unit> =
        update(projectId, buildJsonObject { put("target", target?.let(::JsonPrimitive) ?: JsonNull) })

    /** A star is the person's mark for the sidebar and the Menu; the project itself is not edited. */
    suspend fun star(projectId: String, starred: Boolean): AppResult<Unit> = client.put(
        Endpoints.projectStar(projectId),
        buildJsonObject { put("starred", JsonPrimitive(starred)) }.toString(),
        JsonElement.serializer()
    ).map { }

    suspend fun archive(projectId: String): AppResult<Unit> = update(projectId, archived(true))

    private suspend fun update(projectId: String, fields: JsonElement): AppResult<Unit> =
        client.patch(Endpoints.project(projectId), fields.toString(), JsonElement.serializer()).map { }

    /** Restores one project; its archived sub-projects stay archived, and it lands at the top if its parent is gone. */
    suspend fun unarchive(projectId: String): AppResult<UnarchivedProjectDto> =
        client.patch(Endpoints.project(projectId), archived(false).toString(), UnarchivedProjectDto.serializer())

    private fun archived(on: Boolean): JsonElement = buildJsonObject { put("archived", JsonPrimitive(on)) }

    /** Every project, archived ones included, page after page as the web reads it; the caller keeps the archived. */
    suspend fun withArchived(): AppResult<ProjectListDto> = readAllPages(
        fetch = { cursor ->
            client.get(
                Endpoints.PROJECTS,
                pageQuery(ARCHIVED_PAGE, cursor) + ("include_archived" to "true"),
                ProjectListDto.serializer()
            )
        },
        nextCursor = { it.nextCursor },
        join = { all, page ->
            all.copy(projects = (all.projects + page.projects).distinctBy { it.id }, nextCursor = page.nextCursor)
        }
    )

    private companion object {
        const val ARCHIVED_PAGE = 500
    }
}
