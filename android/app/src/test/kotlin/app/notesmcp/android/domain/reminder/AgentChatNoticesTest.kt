package app.notesmcp.android.domain.reminder

import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatAsking
import app.notesmcp.android.domain.model.ChatKind
import app.notesmcp.android.domain.model.ChatList
import app.notesmcp.android.domain.model.ChatMember
import app.notesmcp.android.domain.model.ChatMode
import app.notesmcp.android.domain.model.UnreadAnswer
import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AgentChatNoticesTest {
    private val now = Instant.parse("2026-12-15T10:00:00Z")

    private fun chat(
        id: String,
        minutesAgo: Long,
        waiting: Int = 0,
        unread: Boolean = false,
        archived: Boolean = false
    ) = Chat(
        id, ChatKind.DIRECT, "Planner", ChatMode.APPROVE, false, archived, emptyList(),
        now.minusSeconds(minutesAgo * 60), "Done", "Planner", waiting, unread,
        if (unread) UnreadAnswer("m-$id-$minutesAgo", now.minusSeconds(minutesAgo * 60), "Planner", "Done") else null
    )

    private fun plan(vararg chats: Chat, shown: Set<String> = emptySet()) =
        AgentChatNotices.plan(ChatList(chats.toList(), emptyList()), now, shown)

    @Test
    fun aFreshAnswerAndAWaitingApprovalAreAnnounced() {
        val notices = plan(chat("a", 2, unread = true), chat("b", 5, waiting = 2), chat("c", 1))
        assertEquals(listOf("a" to 0, "b" to 2), notices.map { it.chatId to it.waiting })
    }

    @Test
    fun oldArchivedOrShownChatsAreNot() {
        val fresh = chat("a", 2, unread = true)
        val shown = plan(fresh).map { it.key }.toSet()
        assertTrue(plan(chat("old", 45, unread = true), chat("gone", 1, unread = true, archived = true)).isEmpty())
        assertTrue(plan(fresh, shown = shown).isEmpty())
    }

    @Test
    fun newActivityInAShownChatIsAnnouncedAgain() {
        val shown = plan(chat("a", 10, unread = true)).map { it.key }.toSet()
        assertEquals(1, plan(chat("a", 1, unread = true), shown = shown).size)
    }

    @Test
    fun yourOwnLaterMessageNeitherRepeatsTheAlertNorBecomesItsText() {
        val answered = chat("a", 5, unread = true)
        val shown = plan(answered).map { it.key }.toSet()
        // You wrote again without opening the chat: its activity and preview are now yours, the answer is unchanged.
        val later = answered.copy(lastActivityAt = now.minusSeconds(60), preview = "and?", previewAuthor = "You")
        assertTrue(plan(later, shown = shown).isEmpty())
        val alert = plan(later).single()
        assertEquals("Planner" to "Done", alert.author to alert.preview)
    }

    @Test
    fun aToolCallWaitingForYourAnswerIsAnnouncedOnceBeforeAWaitingApproval() {
        val ask = ChatAsking("k1", "Planner", "Run npm test", now.minusSeconds(60))
        val asking = chat("a", 3, waiting = 1).copy(asking = ask)
        val alert = plan(asking).single()
        assertEquals("k1", alert.askId)
        assertEquals("Planner" to "Run npm test", alert.author to alert.preview)
        assertTrue(plan(asking, shown = setOf(alert.key)).isEmpty())
        // The next ask in the same chat is a new notice.
        val next = asking.copy(asking = ChatAsking("k2", "Planner", "Edit app.py", now))
        assertEquals(1, plan(next, shown = setOf(alert.key)).size)
    }

    @Test
    fun aWorkingOrStartingAgentAsksForTheNextCheckSoonAndAnIdleOneDoesNot() {
        fun with(state: AgentState, archived: Boolean = false) = chat("a", 1, archived = archived)
            .copy(members = listOf(ChatMember("nmcp_plan", "Planner", "plan", state, null)))
        assertTrue(AgentChatNotices.checkSoon(ChatList(listOf(with(AgentState.WORKING)), emptyList())))
        assertTrue(AgentChatNotices.checkSoon(ChatList(emptyList(), listOf(with(AgentState.STARTING)))))
        assertFalse(AgentChatNotices.checkSoon(ChatList(listOf(with(AgentState.IDLE)), emptyList())))
        assertFalse(
            AgentChatNotices.checkSoon(ChatList(listOf(with(AgentState.WORKING, archived = true)), emptyList()))
        )
    }

    @Test
    fun anAnswerOlderThanTheWindowIsNotAnnouncedBecauseYouWroteRecently() {
        val answer = UnreadAnswer("m-old", now.minusSeconds(45 * 60), "Planner", "Done")
        val chat = chat("a", 1).copy(unread = true, unreadAnswer = answer, preview = "and?", previewAuthor = "You")
        assertTrue(plan(chat).isEmpty())
    }
}
