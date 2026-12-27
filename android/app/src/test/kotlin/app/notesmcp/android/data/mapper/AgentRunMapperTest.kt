package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Fixtures
import app.notesmcp.android.data.remote.dto.AgentChatViewDto
import app.notesmcp.android.data.remote.dto.AgentRunPageDto
import app.notesmcp.android.data.remote.dto.AgentRunsViewDto
import app.notesmcp.android.data.remote.dto.AutomationOverviewDto
import app.notesmcp.android.domain.format.changesUnder
import app.notesmcp.android.domain.model.ChatAutomation
import app.notesmcp.android.domain.model.RunStatus
import java.time.Duration
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class AgentRunMapperTest {
    private val json = ApiClient.defaultJson

    @Test
    fun `runs come grouped by automation with how each stands`() {
        val view = json.decodeFromString(AgentRunsViewDto.serializer(), Fixtures.load("agent_runs_view")).toRunsView()
        val (triage, digest) = view.groups
        assertEquals(1, view.waiting)
        assertEquals(
            listOf(RunStatus.WAITING, RunStatus.WORKING, RunStatus.DONE, RunStatus.SKIPPED),
            triage.runs.map { it.status }
        )
        assertEquals(listOf(null, "Run npm test", null, null), triage.runs.map { it.asking?.label })
        assertNull(triage.runs.first().chatId)
        assertEquals(2, triage.more)
        assertEquals("Done, 5 runs", digest.ongoing?.statusText)
        assertEquals(false, digest.enabled)
    }

    @Test
    fun `a run that waits carries its prompt and the day it has`() {
        val page = json.decodeFromString(AgentRunPageDto.serializer(), Fixtures.load("agent_run_view")).toRunPage()
        assertEquals("Look at Login fails and set its priority.", page.prompt)
        assertEquals(Duration.ofHours(24), Duration.between(page.queuedAt, page.expiresAt))
    }

    @Test
    fun `the overview has every day and where Open goes`() {
        val view = json.decodeFromString(AutomationOverviewDto.serializer(), Fixtures.load("automation_view"))
            .toOverview()
        assertEquals(true, view.asksFirst)
        assertEquals(1, view.notStarted)
        assertEquals(14 to 12, view.days.size to view.days.sumOf { it.ran })
        assertEquals(RunStatus.WAITING, view.openRun?.status)
    }

    @Test
    fun `a run's chat names its automation and its first answer the changes`() {
        val view = json.decodeFromString(AgentChatViewDto.serializer(), Fixtures.load("agent_run_chat")).toChatView()
        assertEquals(ChatAutomation("01JG0AUTOTRIAGE0000000000", "Triage new bugs"), view.chat.automation)
        assertEquals("Look at Crash on start.", view.posts.first().run?.prompt)
        assertEquals(listOf(0, 3), view.posts.indices.map { changesUnder(view.posts, it) })
        // A second answer to the same run does not repeat the line.
        assertEquals(0, changesUnder(view.posts + view.posts.last(), 2))
    }
}
