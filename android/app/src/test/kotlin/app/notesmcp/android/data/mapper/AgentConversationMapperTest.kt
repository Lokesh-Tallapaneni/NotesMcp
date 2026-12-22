package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Fixtures
import app.notesmcp.android.data.remote.dto.AgentConversationLimitsDto
import app.notesmcp.android.data.remote.dto.AgentGroupsViewDto
import app.notesmcp.android.data.remote.dto.AgentPageDto
import app.notesmcp.android.data.remote.dto.AgentSessionCreateRequestDto
import app.notesmcp.android.data.remote.dto.AgentSessionsFormDto
import app.notesmcp.android.data.remote.dto.AgentUsageEventDto
import app.notesmcp.android.data.remote.dto.AgentsViewDto
import app.notesmcp.android.domain.model.ChatMode
import app.notesmcp.android.domain.model.ConversationLimits
import app.notesmcp.android.domain.model.NewAgent
import app.notesmcp.android.domain.model.Usage
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class AgentConversationMapperTest {
    private val json = ApiClient.defaultJson

    @Test
    fun `an agent's card counts its conversations and carries its use and whether it can remember`() {
        val view = json.decodeFromString(AgentsViewDto.serializer(), Fixtures.load("agents_view")).toAgentsView()
        val card = view.agents.single()
        assertEquals("Planner", card.agent.name)
        assertEquals(2 to 1, card.conversations to card.running)
        assertEquals(true, card.canRemember && card.unread)
        assertEquals(Usage(12.4, 220_200_960), card.usage)
        assertEquals(ConversationLimits(idleMinutes = 15, atOnce = 3), view.limits)
        assertEquals(listOf(true), view.held.map { it.hopLimit })
    }

    @Test
    fun `a conversation says whether it runs or waits for a free slot`() {
        val page = json.decodeFromString(AgentPageDto.serializer(), Fixtures.load("agent_page")).toAgentPage()
        val (running, waiting) = page.conversations
        // The page names each conversation: its own title, or "First conversation" for the agent's first.
        assertEquals(listOf("Release notes", "First conversation"), page.conversations.map { it.title })
        assertEquals(true to false, running.running to running.waitingForRoom)
        assertEquals(false to true, waiting.running to waiting.waitingForRoom)
        assertNull(waiting.usage)
    }

    @Test
    fun `a group's card names its members and who can remember`() {
        val view = json.decodeFromString(AgentGroupsViewDto.serializer(), Fixtures.load("agent_groups_view"))
            .toGroupsView()
        val group = view.groups.single()
        assertEquals("Launch", group.name)
        assertEquals(ChatMode.APPROVE, group.mode)
        assertEquals(listOf("Planner"), group.members.map { it.name })
        assertEquals(listOf("Kp3Lr7Qa"), group.remembers)
    }

    @Test
    fun `the limits are read as saved`() {
        val limits = json.decodeFromString(
            AgentConversationLimitsDto.serializer(),
            Fixtures.load("agent_conversation_limits")
        )
        assertEquals(ConversationLimits(15, 3), limits.toLimits())
    }

    @Test
    fun `a live reading sums a group's conversation over its members`() {
        val raw = """{"agents": [
            {"agent": "a1", "cpu_percent": 10.0, "memory_bytes": 100, "conversations": [
                {"chat": "grp:x:1", "cpu_percent": 4.0, "memory_bytes": 40},
                {"chat": "direct:Kp3Lr7Qa", "cpu_percent": 6.0, "memory_bytes": 60}]},
            {"agent": "a2", "cpu_percent": 5.0, "memory_bytes": 50, "conversations": [
                {"chat": "grp:x:1", "cpu_percent": 5.0, "memory_bytes": 50}]}]}"""
        val readings = json.decodeFromString(AgentUsageEventDto.serializer(), raw).toReadings()
        assertEquals(Usage(9.0, 90), readings.byChat["grp:x:1"])
        assertEquals(Usage(10.0, 100), readings.byAgent["a1"])
        assertEquals(Usage(15.0, 150), readings.total)
    }

    @Test
    fun `a reading with nothing running has no total`() {
        val readings = json.decodeFromString(AgentUsageEventDto.serializer(), """{"agents": []}""").toReadings()
        assertNull(readings.total)
        assertEquals(emptyMap<String, Usage>(), readings.byChat)
    }

    @Test
    fun `new agent reads the runtimes, the folders in use and that full access is not given from here`() {
        val form = json.decodeFromString(AgentSessionsFormDto.serializer(), Fixtures.load("agent_sessions_form"))
            .toForm()
        assertEquals(listOf("claude" to true, "codex" to false), form.runtimes.map { it.runtime to it.available })
        assertEquals("codex is not installed", form.runtimes[1].reason)
        assertEquals(false, form.fullHere)
        assertEquals(listOf("/srv/projects/notes-api", "/srv/projects/site"), form.workdirs)
    }

    @Test
    fun `a new agent is sent with the server's field names`() {
        val sent = json.encodeToString(
            AgentSessionCreateRequestDto.serializer(),
            NewAgent("Planner", "Plans the work", "claude", "/srv/p", "ask", null).toRequest()
        )
        assertEquals(true, sent.contains("\"permission_mode\":\"ask\"") && sent.contains("\"workdir\":\"/srv/p\""))
    }
}
