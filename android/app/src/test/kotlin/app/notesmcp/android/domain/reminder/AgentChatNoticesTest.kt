package app.notesmcp.android.domain.reminder

import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatKind
import app.notesmcp.android.domain.model.ChatList
import app.notesmcp.android.domain.model.ChatMode
import java.time.Instant
import org.junit.Assert.assertEquals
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
        now.minusSeconds(minutesAgo * 60), "Done", "Planner", waiting, unread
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
}
