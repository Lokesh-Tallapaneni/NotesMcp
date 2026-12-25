package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.remote.dto.AcceptAllRequestDto
import app.notesmcp.android.data.remote.dto.RestoreChangeRequestDto
import kotlinx.serialization.json.JsonElement

/** Review of the changes agents made: Keep, Undo, put an undone change back, and Keep all. */
class ChangesApi(private val client: ApiClient) {
    suspend fun accept(changeId: Long): AppResult<Unit> = action(Endpoints.changeAccept(changeId))

    suspend fun revert(changeId: Long): AppResult<Unit> = action(Endpoints.changeRevert(changeId))

    /** Takes back a Keep ([kept]) or a Revert; refused when the change has the other review by now. */
    suspend fun restore(changeId: Long, kept: Boolean): AppResult<Unit> = client.post(
        Endpoints.changeRestore(changeId),
        ApiClient.defaultJson.encodeToString(
            RestoreChangeRequestDto.serializer(),
            RestoreChangeRequestDto(was = if (kept) "accepted" else "reverted")
        ),
        strategy = JsonElement.serializer()
    ).map { }

    /** Every waiting change up to [upToId], the newest one the list showed; one that arrives later stays. */
    suspend fun acceptAll(upToId: Long): AppResult<Unit> = client.post(
        Endpoints.CHANGES_ACCEPT_ALL,
        ApiClient.defaultJson.encodeToString(AcceptAllRequestDto.serializer(), AcceptAllRequestDto(upToId)),
        strategy = JsonElement.serializer()
    ).map { }

    private suspend fun action(path: String): AppResult<Unit> =
        client.post(path, strategy = JsonElement.serializer()).map { }
}
