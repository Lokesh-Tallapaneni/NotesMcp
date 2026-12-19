package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Fixtures
import app.notesmcp.android.data.remote.dto.AgentChatListDto
import app.notesmcp.android.data.remote.dto.AgentChatPostDto
import app.notesmcp.android.data.remote.dto.AgentChatSearchDto
import app.notesmcp.android.data.remote.dto.AgentChatStepDto
import app.notesmcp.android.data.remote.dto.AgentChatViewDto
import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.ChatKind
import app.notesmcp.android.domain.model.ChatMode
import app.notesmcp.android.domain.model.HeldReason
import app.notesmcp.android.domain.model.MessageStatus
import app.notesmcp.android.domain.model.StepOutcome
import app.notesmcp.android.domain.model.ToolAsk
import java.time.Instant
import kotlinx.serialization.SerializationException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class AgentChatMapperTest {
    private val json = ApiClient.defaultJson

    private fun view(text: String = Fixtures.load("agent_chat_view")) =
        json.decodeFromString(AgentChatViewDto.serializer(), text).toChatView()

    @Test
    fun `the recorded list keeps recent and older chats with their kind, mode and waiting count`() {
        val list = json.decodeFromString(AgentChatListDto.serializer(), Fixtures.load("agent_chats_list")).toChatList()
        val (pair, direct) = list.recent
        assertEquals(ChatKind.PAIR, pair.kind)
        assertEquals(ChatMode.APPROVE, pair.mode)
        assertEquals(1, pair.waiting)
        // A tool call waiting for your Allow or Deny, which the row and the phone's notice name.
        assertEquals(Triple("k1", "Builder", "Run npm test"), pair.asking?.let { Triple(it.id, it.author, it.label) })
        assertNull(direct.asking)
        // Held because the two agents kept answering each other, not because the chat asks first.
        assertEquals(listOf(true), list.held.map { it.hopLimit })
        assertEquals(AgentState.WORKING, pair.members[0].state)
        assertNull(pair.members[1].agentId)
        // Each managed agent's folder, so the list can show which project a chat is about.
        assertEquals("C:/work/launch", pair.members[0].workdir)
        assertNull(pair.members[1].workdir)
        // An idle agent that asked another one says so, and the list shows it in place of the preview.
        assertEquals("Waiting for Builder", direct.members[0].stateText)
        assertEquals(direct.members[0], direct.waitingMember)
        assertNull(pair.waitingMember)
        val removed = list.older.single().members.single()
        assertEquals(AgentState.REMOVED to "Removed", removed.state to removed.stateText)
        assertEquals(ChatMode.AUTO, direct.mode)
        assertEquals(Instant.parse("2026-12-13T09:40:00Z"), direct.lastActivityAt)
        assertNull(list.older.single().preview)
        assertNull(list.older.single().lastActivityAt)
        // Archived chats come in the same answer, so the screen folds them in without another request.
        assertEquals(listOf("Launch"), list.archived.map { it.title })
        assertEquals(true, list.archived.single().pausedByYou)
        assertEquals(false, list.recent.first().pausedByYou)
        assertEquals(listOf(true, false), list.recent.map { it.unread }.take(2))
        // The Waiting for you queue comes in the same answer, oldest first.
        val held = list.held.single()
        assertEquals(listOf("Builder", "Planner", "delete the old branch?"), listOf(held.author, held.to, held.body))
        assertEquals("pair:0W2UFm9F:Kp3Lr7Qa", held.chatId)
    }

    @Test
    fun `an agent at its usage limit carries when it started and when it ends`() {
        val list = json.decodeFromString(AgentChatListDto.serializer(), Fixtures.load("agent_chats_list")).toChatList()
        val builder = list.archived.single().members.single()
        assertEquals(AgentState.LIMITED, builder.state)
        assertEquals(Instant.parse("2026-12-14T14:30:00Z"), builder.resumeAt)
        assertEquals(Instant.parse("2026-12-14T09:00:00Z"), builder.stateSince)
    }

    @Test
    fun `a search answer maps each found post`() {
        val raw = """{"items": [{"chat_id": "direct:Kp3Lr7Qa", "chat_title": "Planner", "archived": true,
            "post_id": "p1", "author": "You", "created_at": "2026-12-14T09:00:00Z", "snippet": "When is the release?"}]}"""
        val (hit) = json.decodeFromString(AgentChatSearchDto.serializer(), raw).toHits()
        assertEquals("direct:Kp3Lr7Qa", hit.chatId)
        assertEquals(true, hit.archived)
        assertEquals(Instant.parse("2026-12-14T09:00:00Z"), hit.createdAt)
        assertEquals("When is the release?", hit.snippet)
    }

    @Test
    fun `the recorded chat maps posts, queue, approvals and progress`() {
        val chat = view()
        assertEquals(ChatKind.GROUP, chat.chat.kind)
        assertEquals(listOf("Plans the work", null), chat.chat.members.map { it.role })
        assertEquals(listOf("Plans the work", "Builds and ships the app"), chat.chat.members.map { it.job })
        val (mine, answer, held) = chat.posts
        assertEquals(3, answer.steps)
        assertEquals(true, answer.afterRestart)
        assertEquals(true, answer.stopped)
        assertEquals(false, mine.stopped)
        assertEquals(42L, answer.tookS)
        assertNull(mine.tookS)
        assertEquals(mine.id, answer.replyTo)
        assertEquals(HeldReason.APPROVAL, held.held)
        assertEquals(listOf(false, false, true), chat.posts.map { it.hopLimit })
        assertEquals(listOf("01JF1MSG000000000000000004"), chat.held)
        assertEquals("Also add the Android changes", chat.queued.single().body)
        val progress = chat.progress.single()
        assertEquals("Looking at the changes", progress.text)
        assertEquals(
            listOf(StepOutcome.DONE, StepOutcome.RUNNING, StepOutcome.RUNNING),
            progress.steps.map { it.outcome }
        )
        // A helper agent, and a tool call of its own that names it.
        assertEquals(listOf(false, true, false), progress.steps.map { it.helper })
        assertEquals(listOf("", "", "s2"), progress.steps.map { it.parent })
    }

    @Test
    fun `a step still running when its turn ended reads as stopped`() {
        val step = AgentChatStepDto("s1", "Ran npm test", "stopped").toStep()
        assertEquals(StepOutcome.STOPPED, step.outcome)
        // Stored before helpers had a kind: an ordinary tool call of the agent's own.
        assertEquals(false to "", step.helper to step.parent)
    }

    @Test
    fun `a post shows the status that most needs you across its recipients`() {
        val (mine, _, held) = view().posts
        assertEquals(MessageStatus.FAILED, mine.status)
        assertEquals("the agent stopped", mine.recipients[1].reason)
        assertEquals(MessageStatus.WAITING_FOR_APPROVAL, held.status)
        val post = json.decodeFromString(AgentChatPostDto.serializer(), Fixtures.load("agent_chat_post")).toPost()
        assertEquals(MessageStatus.QUEUED, post.status)
    }

    @Test
    fun `every status word the server sends maps to its own status`() {
        val words = mapOf(
            "waiting_for_approval" to MessageStatus.WAITING_FOR_APPROVAL,
            "not_sent" to MessageStatus.NOT_SENT,
            "queued" to MessageStatus.QUEUED,
            "waiting" to MessageStatus.WAITING,
            "sent" to MessageStatus.SENT,
            "read" to MessageStatus.READ,
            "answered" to MessageStatus.ANSWERED,
            "failed" to MessageStatus.FAILED,
            "stopped" to MessageStatus.STOPPED
        )
        assertEquals(words.values.toList(), words.keys.map(::messageStatusOf))
        assertEquals(MessageStatus.UNKNOWN, messageStatusOf("delivered"))
    }

    @Test
    fun `a mode this app does not know asks first rather than sending on its own`() {
        val text = Fixtures.load("agent_chat_view").replaceFirst("\"mode\": \"approve\"", "\"mode\": \"review\"")
        assertEquals(ChatMode.APPROVE, view(text).chat.mode)
    }

    @Test(expected = SerializationException::class)
    fun `a post without its recipients is an error, not a post with no status`() {
        val text = Fixtures.load(
            "agent_chat_post"
        ).replace(Regex("\"recipients\": \\[.*?\\],", RegexOption.DOT_MATCHES_ALL), "")
        json.decodeFromString(AgentChatPostDto.serializer(), text)
    }

    @Test
    fun `a tool call waiting for you comes with the answer in progress`() {
        assertEquals(ToolAsk("k1", "Run npm test", "npm test"), view().progress.single().asking)
    }
}
