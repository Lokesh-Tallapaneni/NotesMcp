package app.notesmcp.android.data.repository

import app.notesmcp.android.core.dispatchers.SingleFlight
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.local.SnapshotDao
import app.notesmcp.android.data.mapper.toOverview
import app.notesmcp.android.data.mapper.toRun
import app.notesmcp.android.data.mapper.toRunPage
import app.notesmcp.android.data.mapper.toRunsView
import app.notesmcp.android.data.remote.AgentRunsApi
import app.notesmcp.android.data.remote.dto.AgentRunPageDto
import app.notesmcp.android.data.remote.dto.AgentRunsViewDto
import app.notesmcp.android.data.remote.dto.AutomationOverviewDto
import app.notesmcp.android.domain.model.AgentRun
import app.notesmcp.android.domain.model.AutomationOverview
import app.notesmcp.android.domain.model.RunPage
import app.notesmcp.android.domain.model.RunsView
import java.util.concurrent.ConcurrentHashMap
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.serialization.json.Json

/** The runs of automations that ask an agent, saved like other answers so they draw offline. */
class AgentRunsRepository(
    private val api: AgentRunsApi,
    private val snapshots: SnapshotDao,
    private val json: Json,
    private val clock: AppClock,
    private val work: CoroutineDispatcher
) {
    /** Automations whose earlier runs were asked for: each refresh reads all of theirs, while the app runs. */
    private val shownWhole: MutableSet<String> = ConcurrentHashMap.newKeySet()

    private val runsFlight = SingleFlight<AppResult<Unit>>()

    /** One read at a time, so a slow older answer never brings back a run you skipped. */
    fun runs(): Resource<RunsView> = OneAtATime(
        DispatchedResource(
            CachedResource(
                "agent-runs",
                AgentRunsViewDto.serializer(),
                snapshots,
                json,
                clock,
                { read() },
                toDomain = { it.toRunsView() }
            ),
            work
        ),
        runsFlight
    )

    /** Lists every kept run of [automationId], not only its latest. */
    suspend fun showEarlier(automationId: String): AppResult<Unit> {
        shownWhole += automationId
        val result = runs().refresh()
        if (result is AppResult.Failure) shownWhole -= automationId
        return result
    }

    private suspend fun read(): AppResult<AgentRunsViewDto> {
        val latest = when (val answer = api.runs()) {
            is AppResult.Failure -> return answer
            is AppResult.Success -> answer.value
        }
        val whole = shownWhole.toList().associateWith { id ->
            when (val answer = api.runs(id)) {
                is AppResult.Success -> answer.value.groups.firstOrNull()
                is AppResult.Failure -> {
                    // Deleted since: its runs are gone from the list too.
                    if (answer.error !is AppError.NotFound) return answer
                    shownWhole -= id
                    null
                }
            }
        }
        return AppResult.Success(latest.copy(groups = latest.groups.map { whole[it.automationId] ?: it }))
    }

    /** One run, dropped when the server no longer keeps it. */
    fun run(runId: String): Resource<RunPage> = DispatchedResource(
        CachedResource(
            "agent-run-$runId",
            AgentRunPageDto.serializer(),
            snapshots,
            json,
            clock,
            { api.run(runId) },
            toDomain = { it.toRunPage() },
            forgetWhenGone = true
        ),
        work
    )

    /** Runs a failed or stopped run again, told the same: the new run. */
    suspend fun runAgain(runId: String): AppResult<AgentRun> = api.again(runId).map { it.run.toRun() }

    /** What one automation did, dropped when the automation is deleted. */
    fun overview(automationId: String): Resource<AutomationOverview> = DispatchedResource(
        CachedResource(
            "automation-$automationId",
            AutomationOverviewDto.serializer(),
            snapshots,
            json,
            clock,
            { api.overview(automationId) },
            toDomain = { it.toOverview() },
            forgetWhenGone = true
        ),
        work
    )
}
