package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.remote.dto.AssigneeRequestDto
import app.notesmcp.android.data.remote.dto.AssigneesDto
import app.notesmcp.android.data.remote.dto.MeDto
import kotlinx.serialization.json.JsonElement

/** Who things are assigned to: an item's assignee, my name for "Assigned to me", and recent names. */
class PeopleApi(private val client: ApiClient) {
    /** Sets or (with null) clears the assignee; local items take free text, synced items go to their source. */
    suspend fun setAssignee(itemId: String, name: String?): AppResult<Unit> = client.post(
        "api/v1/items/$itemId/assignee",
        ApiClient.defaultJson.encodeToString(AssigneeRequestDto.serializer(), AssigneeRequestDto(name)),
        strategy = JsonElement.serializer()
    ).map { }

    suspend fun me(): AppResult<MeDto> = client.get("api/v1/settings/me", strategy = MeDto.serializer())

    suspend fun setMe(name: String): AppResult<MeDto> = client.put(
        "api/v1/settings/me",
        ApiClient.defaultJson.encodeToString(MeDto.serializer(), MeDto(name)),
        strategy = MeDto.serializer()
    )

    suspend fun recentAssignees(): AppResult<AssigneesDto> =
        client.get("api/v1/queries/assignees", strategy = AssigneesDto.serializer())
}
