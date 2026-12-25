package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Fixtures
import app.notesmcp.android.data.remote.dto.AgentPageDto
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Remembering copies the conversation the server names (`remember_from`, possibly not the latest shown or an
 * archived one), and is offered only when there is one, as on the web.
 */
class AgentPageRememberTest {
    private val json = ApiClient.defaultJson

    private fun page(rememberFrom: String?) =
        json.decodeFromString(AgentPageDto.serializer(), Fixtures.load("agent_page"))
            .copy(rememberFrom = rememberFrom)
            .toAgentPage()

    @Test
    fun `remembering names the conversation the server would copy`() {
        val page = json.decodeFromString(AgentPageDto.serializer(), Fixtures.load("agent_page")).toAgentPage()
        assertEquals("First conversation", page.rememberSource)
        assertTrue(page.canStartRemembering)
    }

    @Test
    fun `an agent with no saved session offers no remembering`() {
        val page = page(rememberFrom = null)
        assertNull(page.rememberSource)
        assertFalse(page.canStartRemembering)
    }
}
