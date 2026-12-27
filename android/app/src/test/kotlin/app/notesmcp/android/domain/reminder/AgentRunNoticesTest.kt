package app.notesmcp.android.domain.reminder

import app.notesmcp.android.domain.model.AgentRun
import app.notesmcp.android.domain.model.ChatAsking
import app.notesmcp.android.domain.model.OngoingRuns
import app.notesmcp.android.domain.model.RunGroup
import app.notesmcp.android.domain.model.RunStatus
import app.notesmcp.android.domain.model.RunsView
import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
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
        assertEquals(true, notice.fresh)
        // Known already: it may only correct a notice that is showing.
        assertEquals(false, AgentRunNotices.plan(seen, notice.keys.toSet())?.fresh)
        assertNull(AgentRunNotices.plan(view(run("2", 1, RunStatus.DONE)), emptySet()))
    }

    @Test
    fun `a new run beside a waiting one is one notice that opens the oldest`() {
        val notice = checkNotNull(AgentRunNotices.plan(view(run("new", 1), run("old", 90)), setOf("run:old")))
        assertEquals("old" to 2, notice.runId to notice.waiting)
        assertEquals(true, notice.fresh)
    }

    @Test
    fun `what the agent of a run asks is announced once, with the call to answer`() {
        val at = now.minusSeconds(60)
        val asking = run("1", 5, RunStatus.WORKING).copy(chatId = "c1", asking = ChatAsking("k1", "Bot", "Edit", at))
        val seen = view(asking)
        val alert = AgentRunNotices.asks(seen, now, emptySet()).single()
        assertEquals(
            listOf("c1", "Item 1", "k1", "Edit"),
            listOf(alert.chatId, alert.title, alert.askId, alert.preview)
        )
        assertEquals(emptyList<ChatAlert>(), AgentRunNotices.asks(seen, now, setOf(alert.key)))
        // Refused by itself after 30 minutes, so an old one is not worth a notice.
        assertEquals(emptyList<ChatAlert>(), AgentRunNotices.asks(seen, now.plusSeconds(3_600), emptySet()))
    }

    @Test
    fun `an ask in the one ongoing chat is announced under the automation's name`() {
        val ask = ChatAsking("k1", "Bot", "Edit", now)
        val ongoing = OngoingRuns("c1", RunStatus.WORKING, "Working", ask, now)
        val seen = RunsView(listOf(RunGroup("a", "Triage", true, 0, 1, ongoing, emptyList(), 0)), 0)
        assertEquals(
            "Triage" to "k1",
            AgentRunNotices.asks(seen, now, emptySet()).single().let {
                it.title to it.askId
            }
        )
        assertTrue(AgentRunNotices.checkSoon(seen))
    }

    @Test
    fun `another look soon only while a run works`() {
        assertTrue(AgentRunNotices.checkSoon(view(run("1", 1, RunStatus.WORKING))))
        // Its agent may be stopped for days.
        assertFalse(AgentRunNotices.checkSoon(view(run("1", 1, RunStatus.QUEUED))))
        assertFalse(AgentRunNotices.checkSoon(view(run("1", 1), run("2", 1, RunStatus.DONE))))
    }
}
