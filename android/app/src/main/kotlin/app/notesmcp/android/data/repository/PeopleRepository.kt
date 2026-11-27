package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.flatMap
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.local.SnapshotDao
import app.notesmcp.android.data.remote.PeopleApi
import app.notesmcp.android.data.remote.dto.AssigneesDto
import app.notesmcp.android.data.remote.dto.MeDto
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.serialization.json.Json

/** My name (for "Assigned to me") and recent assignee names, saved like other answers so they work offline. */
class PeopleRepository(
    private val api: PeopleApi,
    private val snapshots: SnapshotDao,
    private val json: Json,
    private val clock: AppClock,
    private val work: CoroutineDispatcher
) {
    /** The name set in Settings, trimmed; empty when none. */
    fun me(): Resource<String> = DispatchedResource(
        CachedResource("settings-me", MeDto.serializer(), snapshots, json, clock, { api.me() }, toDomain = {
            it.name.trim()
        }),
        work
    )

    /** Names used lately on this server, newest first, for suggestions. */
    fun recent(): Resource<List<String>> = DispatchedResource(
        CachedResource(
            "assignees",
            AssigneesDto.serializer(),
            snapshots,
            json,
            clock,
            { api.recentAssignees() },
            toDomain = { it.assignees }
        ),
        work
    )

    /** Saves my name on the server, then reads it back so every screen shows the stored (trimmed) value. */
    suspend fun saveMyName(name: String): AppResult<Unit> = api.setMe(name.trim()).flatMap { me().refresh() }
}
