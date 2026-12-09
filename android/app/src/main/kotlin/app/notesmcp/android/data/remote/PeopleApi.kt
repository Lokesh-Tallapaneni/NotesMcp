package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.remote.dto.ClearableField
import app.notesmcp.android.data.remote.dto.ItemPatchDto
import app.notesmcp.android.data.remote.dto.MeDto
import app.notesmcp.android.data.remote.dto.ProjectPeopleDto
import kotlinx.serialization.json.JsonElement

/** Who things are assigned to: an item's assignee, my name for "Assigned to me", and a project's people. */
class PeopleApi(private val client: ApiClient) {
    /** Sets or (with null) clears the assignee: a person's id from the project's people (a local item: a name). */
    suspend fun setAssignee(itemId: String, name: String?): AppResult<Unit> {
        val patch = if (name.isNullOrBlank()) {
            ItemPatchDto(clear = setOf(ClearableField.ASSIGNEE))
        } else {
            ItemPatchDto(assignee = name)
        }
        val body = patch.encode(ApiClient.defaultJson)
        return client.patch(Endpoints.item(itemId), body, JsonElement.serializer()).map { }
    }

    suspend fun me(): AppResult<MeDto> = client.get(Endpoints.ME, strategy = MeDto.serializer())

    suspend fun setMe(name: String): AppResult<MeDto> = client.put(
        Endpoints.ME,
        ApiClient.defaultJson.encodeToString(MeDto.serializer(), MeDto(name)),
        strategy = MeDto.serializer()
    )

    suspend fun projectPeople(projectId: String): AppResult<ProjectPeopleDto> =
        client.get(Endpoints.projectPeople(projectId), strategy = ProjectPeopleDto.serializer())
}
