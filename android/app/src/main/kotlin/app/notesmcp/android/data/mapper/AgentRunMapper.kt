package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.dto.AgentRunDto
import app.notesmcp.android.data.remote.dto.AgentRunGroupDto
import app.notesmcp.android.data.remote.dto.AgentRunPageDto
import app.notesmcp.android.data.remote.dto.AgentRunsViewDto
import app.notesmcp.android.data.remote.dto.AutomationOverviewDto
import app.notesmcp.android.domain.model.AgentRun
import app.notesmcp.android.domain.model.AutomationOverview
import app.notesmcp.android.domain.model.OngoingRuns
import app.notesmcp.android.domain.model.RunDay
import app.notesmcp.android.domain.model.RunDid
import app.notesmcp.android.domain.model.RunGroup
import app.notesmcp.android.domain.model.RunPage
import app.notesmcp.android.domain.model.RunStatus
import app.notesmcp.android.domain.model.RunsView
import java.time.LocalDate

fun AgentRunsViewDto.toRunsView() = RunsView(groups.map { it.toGroup() }, waiting)

private fun AgentRunGroupDto.toGroup() = RunGroup(
    automationId,
    name,
    enabled,
    waiting,
    runsThisWeek,
    ongoing?.let {
        OngoingRuns(it.chatId, runStatusOf(it.status), it.statusText, it.asking?.toChatAsking(), instantOf(it.at))
    },
    runs.map { it.toRun() },
    more
)

fun AgentRunDto.toRun() = AgentRun(
    id = id,
    automationId = automationId,
    title = title,
    status = runStatusOf(status),
    statusText = statusText,
    agentName = agentName,
    itemId = itemId,
    recordId = recordId,
    chatId = chatId,
    changes = changes,
    asking = asking?.toChatAsking(),
    at = instantOf(at)
)

fun AgentRunPageDto.toRunPage() =
    RunPage(run.toRun(), automationName, prompt, about, instantOf(queuedAt), expiresAt?.let(::instantOf))

fun AutomationOverviewDto.toOverview() = AutomationOverview(
    automationId = automationId,
    name = name,
    enabled = enabled,
    agentName = agentName,
    asksFirst = start?.let { it == "ask" },
    waiting = waiting,
    ran = ran,
    skipped = skipped,
    notStarted = notStarted,
    usualSeconds = usualSeconds,
    days = days.map { RunDay(LocalDate.parse(it.date), it.ran, it.skipped) },
    did = did.map { RunDid(it.label, it.count) },
    changes = changes,
    openRun = openRun?.toRun()
)

private fun runStatusOf(value: String) = when (value) {
    "waiting" -> RunStatus.WAITING
    "queued" -> RunStatus.QUEUED
    "working" -> RunStatus.WORKING
    "done" -> RunStatus.DONE
    "skipped" -> RunStatus.SKIPPED
    "failed" -> RunStatus.FAILED
    else -> RunStatus.UNKNOWN
}
