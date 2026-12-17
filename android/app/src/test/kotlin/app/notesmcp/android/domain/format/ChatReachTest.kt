package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatKind
import app.notesmcp.android.domain.model.ChatMember
import app.notesmcp.android.domain.model.ChatMode
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ChatReachTest {
    private val planner = ChatMember("Kp3Lr7Qa", "Planner", "a1", AgentState.IDLE, "Running")
    private val gone = ChatMember("Gn0Ne111", "Testing", null, AgentState.REMOVED, "Removed")

    private fun chat(kind: ChatKind, vararg members: ChatMember) =
        Chat("c", kind, "t", ChatMode.APPROVE, false, false, members.toList(), null, null, null, 0)

    @Test
    fun aNewChatOffersOnlyAgentsThatCanStillGetMessages() {
        val chats = listOf(chat(ChatKind.DIRECT, planner), chat(ChatKind.DIRECT, gone), chat(ChatKind.GROUP, planner))
        assertEquals(listOf(planner), newChatAgents(chats))
    }

    @Test
    fun anAgentWithSeveralConversationsIsOfferedOnce() {
        val chats = listOf(chat(ChatKind.DIRECT, planner), chat(ChatKind.DIRECT, planner))
        assertEquals(listOf(planner), newChatAgents(chats))
    }

    @Test
    fun aChatOfRemovedAgentsOrNoneReachesNobody() {
        assertEquals(listOf(planner), reachableMembers(chat(ChatKind.GROUP, planner, gone)))
        assertTrue(reachableMembers(chat(ChatKind.DIRECT, gone)).isEmpty())
        assertTrue(reachableMembers(chat(ChatKind.GROUP)).isEmpty())
    }
}
