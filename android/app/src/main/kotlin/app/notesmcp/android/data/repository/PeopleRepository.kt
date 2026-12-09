package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.flatMap
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.local.SnapshotDao
import app.notesmcp.android.data.mapper.toDomain
import app.notesmcp.android.data.remote.PeopleApi
import app.notesmcp.android.data.remote.dto.MeDto
import app.notesmcp.android.data.remote.dto.ProjectPeopleDto
import app.notesmcp.android.domain.model.ProjectPeople
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.serialization.json.Json

/** My name (for "Assigned to me") and each project's people, saved like other answers so they work offline. */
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

    /** The people an item of [projectId] can be assigned to or mention, kept per project for offline use. */
    fun forProject(projectId: String): Resource<ProjectPeople> = DispatchedResource(
        CachedResource(
            "people-$projectId",
            ProjectPeopleDto.serializer(),
            snapshots,
            json,
            clock,
            { api.projectPeople(projectId) },
            toDomain = { it.toDomain() }
        ),
        work
    )

    /** Saves my name on the server, then reads it back so every screen shows the stored (trimmed) value. */
    suspend fun saveMyName(name: String): AppResult<Unit> = api.setMe(name.trim()).flatMap { me().refresh() }
}
