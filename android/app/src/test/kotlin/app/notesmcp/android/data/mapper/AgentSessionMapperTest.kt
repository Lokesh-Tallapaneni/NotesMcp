package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Fixtures
import app.notesmcp.android.data.remote.dto.AgentSessionsDto
import app.notesmcp.android.data.remote.dto.AgentTurnsDto
import app.notesmcp.android.domain.model.AgentMainAction
import app.notesmcp.android.domain.model.AgentPermission
import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.PausedPair
import app.notesmcp.android.domain.model.TurnOutcome
import java.time.Instant
import kotlinx.serialization.SerializationException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test

class AgentSessionMapperTest {
    private val json = ApiClient.defaultJson
    private fun list() = json.decodeFromString(AgentSessionsDto.serializer(), Fixtures.load("agent_sessions_list"))
        .toRunningAgents()

    @Test
    fun `the recorded list maps state, permission, runtime and limit`() {
        val running = list()
        val (planner, builder) = running.agents
        assertEquals(AgentState.WORKING, planner.state)
        assertEquals(AgentPermission.READ_ONLY, planner.permission)
        assertEquals("Claude Code", planner.runtimeLabel)
        assertEquals(Instant.parse("2026-12-12T09:30:00Z"), planner.workingSince)
        assertEquals(AgentState.FAILED, builder.state)
        assertEquals("hermes-acp exited with code 1: no API key", builder.lastError)
        assertEquals(20, running.pairLimit)
        assertFalse(running.canManage)
    }

    @Test
    fun `the main action follows the state as on the web`() {
        val (planner, builder) = list().agents
        assertEquals(AgentMainAction.STOP, planner.mainAction)
        assertEquals(AgentMainAction.RESTART, builder.mainAction)
        assertEquals(AgentMainAction.START, planner.copy(state = AgentState.STOPPED).mainAction)
    }

    @Test
    fun `a pair both agents list is shown once`() {
        assertEquals(listOf(PausedPair("0W2UFm9F|s5XyitYJ", "Planner", "Builder")), list().pausedPairs)
    }

    @Test
    fun `a start time on an agent that is not working is ignored`() {
        val text = Fixtures.load("agent_sessions_list").replace("\"state\": \"working\"", "\"state\": \"idle\"")
        val agent = json.decodeFromString(AgentSessionsDto.serializer(), text).toRunningAgents().agents[0]
        assertNull(agent.workingSince)
    }

    @Test
    fun `a state this app does not know keeps the server's words`() {
        val text = Fixtures.load("agent_sessions_list").replace("\"state\": \"working\"", "\"state\": \"paused\"")
        val agent = json.decodeFromString(AgentSessionsDto.serializer(), text).toRunningAgents().agents[0]
        assertEquals(AgentState.UNKNOWN, agent.state)
        assertEquals("Answering a message", agent.stateText)
    }

    @Test(expected = SerializationException::class)
    fun `an agent without a name is an error, not a blank row`() {
        val text = Fixtures.load("agent_sessions_list").replace("\"name\": \"Planner\",", "")
        json.decodeFromString(AgentSessionsDto.serializer(), text)
    }

    @Test
    fun `the recorded turns map outcome, attempt, message and reply`() {
        val turns = json.decodeFromString(AgentTurnsDto.serializer(), Fixtures.load("agent_sessions_turns"))
            .items.map { it.toTurn() }
        val (failed, done) = turns
        assertEquals(TurnOutcome.FAILED, failed.outcome)
        assertEquals(2, failed.attempt)
        assertNull(failed.incoming)
        assertEquals(TurnOutcome.DONE, done.outcome)
        assertEquals("Which tests cover the turns page?", done.incoming)
        assertEquals(Instant.parse("2026-12-12T09:30:12Z"), done.endedAt)
    }
}
