package app.notesmcp.android.ui.feature.lists

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.AgentRun
import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatKind
import app.notesmcp.android.domain.model.ChatMember
import app.notesmcp.android.domain.model.ChatMode
import app.notesmcp.android.domain.model.ChatPost
import app.notesmcp.android.domain.model.ChatView
import app.notesmcp.android.domain.model.HeldReason
import app.notesmcp.android.domain.model.MessageStatus
import app.notesmcp.android.domain.model.Recipient
import app.notesmcp.android.domain.model.RunPage
import app.notesmcp.android.domain.model.RunStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class AgentChatBodyTest {
    @get:Rule
    val rule = createComposeRule()

    private val at = Instant.parse("2026-12-13T10:00:00Z")
    private val planner = ChatMember("Kp3Lr7Qa", "Planner", "a1", AgentState.IDLE, "Running")
    private val chat = Chat(
        "direct:Kp3Lr7Qa", ChatKind.DIRECT, "Planner", ChatMode.APPROVE, paused = false, archived = false,
        members = listOf(planner), lastActivityAt = at, preview = null, previewAuthor = null, waiting = 0
    )

    @Test
    fun anAgentsMarkdownAnswerReadsAsFormattedText() {
        val answer = ChatPost(
            "p1", chat.id, "Planner", planner.prefix, false, "**Done**\n\n- first step\n- second step", at,
            replyTo = null, mentions = emptyList(), mentionsAll = false, held = null, editedBy = null,
            notice = false, recipients = emptyList(), steps = 0
        )
        val view = ChatView(chat, listOf(answer), emptyList(), emptyList(), emptyList(), null)
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                AgentChatScreen(AgentChatState(view = view), {
                }, AgentActions(allowed = false, onCatalog = {}), {}, noRunLinks)
            }
        }
        rule.waitForIdle()
        rule.onNodeWithText("Done").assertIsDisplayed()
        rule.onNodeWithText("first step", substring = true).assertIsDisplayed()
        rule.onNodeWithText("**Done**", substring = true).assertDoesNotExist()
    }

    @Test
    fun theAnswerToARunDoesNotRepeatThePromptAboveIt() {
        val run = AgentRun(
            "r1", "au1", "Login fails", RunStatus.DONE, "Done", "Planner", null, null, chat.id, 0, null, at
        )
        val prompt = ChatPost(
            "p1", chat.id, "You", "local", true, "Look at Login fails", at, replyTo = null, mentions = emptyList(),
            mentionsAll = false, held = null, editedBy = null, notice = false, recipients = emptyList(), steps = 0,
            run = RunPage(run, "Triage", "Look at Login fails", "", at, null)
        )
        val answer = prompt.copy(
            id = "p2",
            author = "Planner",
            authorPrefix = planner.prefix,
            mine = false,
            body = "Set to high.",
            replyTo = "p1",
            run = null
        )
        val view = ChatView(chat, listOf(prompt, answer), emptyList(), emptyList(), emptyList(), null)
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                AgentChatScreen(AgentChatState(view = view), {
                }, AgentActions(allowed = false, onCatalog = {}), {}, noRunLinks)
            }
        }
        rule.waitForIdle()
        rule.onNodeWithText("Set to high.").assertIsDisplayed()
        rule.onNodeWithText("Look at Login fails").assertIsDisplayed()
        rule.onNodeWithText("You: Look at", substring = true).assertDoesNotExist()
    }

    @Test
    fun aRunThatFailedRunsAgainInsteadOfBeingSentAgain() {
        val run = AgentRun(
            "r1", "au1", "Login fails", RunStatus.FAILED, "Stopped by you", "Planner", null, null, chat.id, 0, null, at
        )
        val prompt = ChatPost(
            "p1", chat.id, "You", "local", true, "Look at it", at, replyTo = null, mentions = emptyList(),
            mentionsAll = false, held = null, editedBy = null, notice = false,
            recipients = listOf(Recipient("p1", planner.prefix, "Planner", MessageStatus.ANSWERED, null)), steps = 0,
            run = RunPage(run, "Triage", "Look at it", "", at, null)
        )
        val events = mutableListOf<ChatEvent>()
        val view = ChatView(chat, listOf(prompt), emptyList(), emptyList(), emptyList(), null)
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                AgentChatScreen(AgentChatState(view = view), {
                    events += it
                }, AgentActions(allowed = false, onCatalog = {}), {}, noRunLinks)
            }
        }
        // Stopped part way: its message was answered, the run was not finished.
        rule.onNodeWithText("Stopped by you").assertIsDisplayed()
        rule.onNodeWithText("Send again").assertDoesNotExist()
        rule.onNodeWithText("Run again").performClick()
        assertEquals(ChatEvent.RunAgain(prompt, "r1"), events.last())
    }

    @Test
    fun aGroupSaysInWordsWhetherEachAgentRuns() {
        val builder = ChatMember("Bd4Qx9Lm", "Builder", "a2", AgentState.WORKING, "Answering a message")
        val running = planner.copy(stateText = "Running")
        val group = chat.copy(
            id = "group:g1",
            kind = ChatKind.GROUP,
            title = "Launch",
            members = listOf(running, builder)
        )
        val view = ChatView(group, emptyList(), emptyList(), emptyList(), emptyList(), null)
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                AgentChatScreen(AgentChatState(view = view), {
                }, AgentActions(allowed = false, onCatalog = {}), {}, noRunLinks)
            }
        }
        rule.waitForIdle()
        rule.onNodeWithText("Running").assertIsDisplayed()
        rule.onNodeWithText("Answering a message").assertIsDisplayed()
        rule.onNodeWithText("Builder").assertIsDisplayed()
    }

    @Test
    fun aMessageHeldBecauseAgentsKeepAnsweringEachOtherSaysSo() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                AgentChatScreen(
                    AgentChatState(view = heldBetweenAgents(hopLimit = true)),
                    {},
                    AgentActions(allowed = true, onCatalog = {}),
                    {},
                    noRunLinks
                )
            }
        }
        rule.waitForIdle()
        rule.onNodeWithText("Waiting for your approval: these agents keep answering each other").assertIsDisplayed()
    }

    @Test
    fun aMessageHeldByAChatThatAsksFirstSaysOnlyThatItWaits() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                AgentChatScreen(
                    AgentChatState(view = heldBetweenAgents(hopLimit = false)),
                    {},
                    AgentActions(allowed = true, onCatalog = {}),
                    {},
                    noRunLinks
                )
            }
        }
        rule.waitForIdle()
        rule.onNodeWithText("Waiting for your approval").assertIsDisplayed()
        rule.onNodeWithText("keep answering", substring = true).assertDoesNotExist()
    }

    private fun heldBetweenAgents(hopLimit: Boolean): ChatView {
        val pair = chat.copy(id = "pair:Bd4Qx9Lm:Kp3Lr7Qa", kind = ChatKind.PAIR, title = "Builder and Planner")
        val held = ChatPost(
            "p2", pair.id, "Builder", "Bd4Qx9Lm", false, "one more round?", at,
            replyTo = null, mentions = emptyList(), mentionsAll = false, held = HeldReason.APPROVAL,
            editedBy = null, notice = false,
            recipients = listOf(Recipient("p2", planner.prefix, "Planner", MessageStatus.WAITING_FOR_APPROVAL, null)),
            steps = 0, hopLimit = hopLimit
        )
        return ChatView(pair, listOf(held), emptyList(), emptyList(), emptyList(), null)
    }
}
