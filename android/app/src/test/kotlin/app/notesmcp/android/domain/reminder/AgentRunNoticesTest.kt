package app.notesmcp.android.domain.reminder

import app.notesmcp.android.domain.model.AgentRun
import app.notesmcp.android.domain.model.RunGroup
import app.notesmcp.android.domain.model.RunStatus
import app.notesmcp.android.domain.model.RunsView
import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class AgentRunNoticesTest {
    private val now = Instant.parse("2026-12-27T10:00:00Z")

    private fun run(id: String, minutesAgo: Long, status: RunStatus = RunStatus.WAITING) =
        AgentRun(id, "a", "Item $id", status, "", "Bot", null, null, null, 0, null, now.minusSeconds(minutesAgo * 60))

    private fun view(vararg runs: AgentRun): RunsView {
        val waiting = runs.count { it.status == RunStatus.WAITING }
        return RunsView(listOf(RunGroup("a", "Triage", true, waiting, runs.size, null, runs.toList(), 0)), waiting)
    }

    @Test
    fun `a waiting run is announced once, and one that ended never`() {
        val seen = view(run("1", 5), run("2", 1, RunStatus.DONE))
        val notice = checkNotNull(AgentRunNotices.plan(seen, emptySet()))
        assertEquals(
            listOf("1", "Triage", "Item 1", 1),
            listOf(notice.runId, notice.automation, notice.title, notice.waiting)
        )
        assertNull(AgentRunNotices.plan(seen, notice.keys.toSet()))
        assertNull(AgentRunNotices.plan(view(run("2", 1, RunStatus.DONE)), emptySet()))
    }

    @Test
    fun `a new run beside a waiting one is one notice that opens the oldest`() {
        val notice = checkNotNull(AgentRunNotices.plan(view(run("new", 1), run("old", 90)), setOf("run:old")))
        assertEquals("old" to 2, notice.runId to notice.waiting)
    }
}
