package app.notesmcp.android.ui.feature.lists

import app.notesmcp.android.domain.model.AgentMainAction
import app.notesmcp.android.domain.model.AgentState
import org.junit.Assert.assertEquals
import org.junit.Test

class AgentPartsTest {
    @Test
    fun `the agent button follows its state as on the web`() {
        assertEquals(AgentMainAction.START, mainActionFor(AgentState.STOPPED))
        assertEquals(AgentMainAction.START, mainActionFor(null))
        assertEquals(AgentMainAction.RESTART, mainActionFor(AgentState.FAILED))
        assertEquals(AgentMainAction.STOP, mainActionFor(AgentState.WORKING))
        assertEquals(AgentMainAction.STOP, mainActionFor(AgentState.IDLE))
    }

    @Test
    fun `the More sheet lists Restart once, and only beside Stop`() {
        assertEquals(listOf(AgentMainAction.RESTART), moreActionsFor(AgentState.FAILED))
        assertEquals(listOf(AgentMainAction.START), moreActionsFor(AgentState.STOPPED))
        assertEquals(listOf(AgentMainAction.STOP, AgentMainAction.RESTART), moreActionsFor(AgentState.WORKING))
    }
}
