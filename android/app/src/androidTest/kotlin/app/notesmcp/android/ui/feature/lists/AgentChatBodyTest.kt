package app.notesmcp.android.ui.feature.lists

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatKind
import app.notesmcp.android.domain.model.ChatMember
import app.notesmcp.android.domain.model.ChatMode
import app.notesmcp.android.domain.model.ChatPost
import app.notesmcp.android.domain.model.ChatView
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import java.time.Instant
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
                AgentChatScreen(AgentChatState(view = view), {}, AgentActions(allowed = false, onCatalog = {}), {})
            }
        }
        rule.waitForIdle()
        rule.onNodeWithText("Done").assertIsDisplayed()
        rule.onNodeWithText("first step", substring = true).assertIsDisplayed()
        rule.onNodeWithText("**Done**", substring = true).assertDoesNotExist()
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
                AgentChatScreen(AgentChatState(view = view), {}, AgentActions(allowed = false, onCatalog = {}), {})
            }
        }
        rule.waitForIdle()
        rule.onNodeWithText("Running").assertIsDisplayed()
        rule.onNodeWithText("Answering a message").assertIsDisplayed()
        rule.onNodeWithText("Builder").assertIsDisplayed()
    }
}
