package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.local.SnapshotDao
import app.notesmcp.android.data.mapper.toGraph
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.data.remote.dto.GraphDto
import app.notesmcp.android.domain.model.Graph
import app.notesmcp.android.domain.model.MapCluster
import app.notesmcp.android.domain.model.MapOverview
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.serialization.json.Json

/** The NONE id the server uses for items without a project, in `project_id`. */
private const val NO_PROJECT = "none"

/**
 * The Map at any size. It asks for clusters first: above the server's threshold the Map lists projects and opens one
 * at a time; below it reads the map items (only those with a dependency). An older server ignores the parameters and
 * sends the whole graph, which is used as before.
 */
class MapRepository(
    private val api: NotesApi,
    private val snapshots: SnapshotDao,
    private val json: Json,
    private val clock: AppClock,
    private val work: CoroutineDispatcher
) {
    fun overview(): Resource<MapOverview> = DispatchedResource(
        CachedResource("map", GraphDto.serializer(), snapshots, json, clock, ::fetchOverview, toDomain = ::overviewOf),
        work
    )

    /** One cluster's items and the dependencies between them. */
    fun cluster(projectId: String?): Resource<Graph> = DispatchedResource(
        CachedResource(
            "map:${projectId ?: NO_PROJECT}",
            GraphDto.serializer(),
            snapshots,
            json,
            clock,
            { api.graph(mapOf("view" to "map", "project_id" to (projectId ?: NO_PROJECT))) },
            toDomain = GraphDto::toGraph
        ),
        work
    )

    private suspend fun fetchOverview(): AppResult<GraphDto> {
        val first = when (val result = api.graph(mapOf("clusters" to "1"))) {
            is AppResult.Failure -> return result
            is AppResult.Success -> result.value
        }
        val small = first.view == "clusters" && first.total <= first.threshold
        return if (small) api.graph(mapOf("view" to "map")) else AppResult.Success(first)
    }

    private fun overviewOf(dto: GraphDto): MapOverview = if (dto.view == "clusters") {
        MapOverview.Clusters(
            dto.total,
            dto.clusters.map { MapCluster(it.projectId, it.path.ifBlank { it.name }, it.nodes, it.blocked, it.overdue) }
        )
    } else {
        MapOverview.Board(dto.toGraph())
    }
}
